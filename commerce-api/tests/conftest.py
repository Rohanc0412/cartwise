import asyncio
import gzip
from collections.abc import Callable, Iterator
from pathlib import Path

import asyncpg
import pytest
from alembic.config import Config
from cartwise_pipelines.ingest.clean import clean_category
from cartwise_pipelines.ingest.files import CategoryFiles, SourceVersion
from cartwise_pipelines.ingest.load import load_catalog
from commerce_api.main import create_app
from commerce_api.settings import Settings
from container_fixtures import connect_postgres, connect_redis, migrate
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import make_url
from testcontainers.community.postgres import PostgresContainer

ALEMBIC_INI = Path(__file__).parents[1] / "alembic.ini"
PIPELINE_FIXTURES = Path(__file__).parents[2] / "pipelines" / "tests" / "fixtures"

type Query = Callable[[str], list[asyncpg.Record]]
type NewDatabase = Callable[[str], Settings]

# The fixture data has almost no helpful votes and random stock. The votes and times repeat, so that
# sorting has ties.
ADJUST_FIXTURES = """
UPDATE reviews SET helpful_votes = id % 3,
    timestamp = date_trunc('second', timestamp) + id % 4 * interval '1 microsecond';
UPDATE inventory SET available = 5;
UPDATE inventory SET available = 4 WHERE product_id = 'P02';
UPDATE inventory SET available = 1 WHERE product_id = 'P03';
UPDATE inventory SET available = 0 WHERE product_id = 'P04';
DELETE FROM inventory WHERE product_id = 'P05';
"""


@pytest.fixture(scope="session")
def postgres_url(postgres: PostgresContainer) -> str:
    """The URL of the default database, which only the tests of the migrations change."""
    return postgres.get_connection_url(driver="asyncpg")


@pytest.fixture(scope="session")
def new_database(postgres_url: str) -> NewDatabase:
    """Create a separate database with the current schema and return the settings for it."""
    server = make_url(postgres_url)

    async def create(name: str) -> None:
        url = server.set(drivername="postgresql").render_as_string(hide_password=False)
        connection = await connect_postgres(url)
        await connection.execute(f'CREATE DATABASE "{name}"')
        await connection.close()

    def new(name: str) -> Settings:
        asyncio.run(create(name))
        config = Config(ALEMBIC_INI)
        config.attributes["url"] = server.set(database=name)
        migrate(config)
        return Settings.model_validate(
            {
                "postgres_host": server.host,
                "postgres_port": server.port,
                "postgres_user": server.username,
                "postgres_password": server.password,
                "postgres_db": name,
                # Else the orders of the tests would reach the local Redpanda.
                "outbox_publish_seconds": 3600,
            }
        )

    return new


@pytest.fixture(scope="session")
def redis_address(redis_url: str) -> dict[str, str | int]:
    """The address of the test Redis, as fields of the settings."""
    with Redis.from_url(redis_url) as redis:
        address = redis.connection_pool.connection_kwargs
    return {"redis_host": address["host"], "redis_port": address["port"]}


@pytest.fixture
def redis(redis_url: str) -> Iterator[Redis]:
    """An empty Redis."""
    with connect_redis(redis_url, decode_responses=True) as redis:
        redis.flushdb()
        yield redis


@pytest.fixture(scope="session")
def catalog_settings(
    new_database: NewDatabase, tmp_path_factory: pytest.TempPathFactory
) -> Settings:
    """Settings for a separate database that holds the fixture products of the pipelines."""
    folder = tmp_path_factory.mktemp("catalog")
    raw = CategoryFiles(folder / "raw", "Fixtures")
    raw.folder.mkdir(parents=True)
    for file, prefix in ((raw.meta, "meta_"), (raw.reviews, "")):
        names = (f"{prefix}Tiny.jsonl", f"{prefix}Dirty.jsonl")
        content = b"".join((PIPELINE_FIXTURES / name).read_bytes() for name in names)
        file.write_bytes(gzip.compress(content))
        SourceVersion(
            url=f"https://example.test/{file.name}", size=1, etag=None, last_modified=None
        ).save(file)
    clean_category(raw, folder / "clean", cap=100, min_reviews=1)

    settings = new_database("catalog")
    catalog = settings.database_url.set(drivername="postgresql")

    async def load() -> None:
        connection = await connect_postgres(catalog.render_as_string(hide_password=False))
        await load_catalog(connection, folder / "clean")
        await connection.execute(ADJUST_FIXTURES)
        await connection.close()

    asyncio.run(load())
    return settings


@pytest.fixture(scope="session")
def client(catalog_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(catalog_settings)) as client:
        yield client


@pytest.fixture(scope="session")
def query(catalog_settings: Settings) -> Query:
    """Run SQL on the catalog, to compare the answers of the API with the tables."""
    url = catalog_settings.database_url.set(drivername="postgresql")

    async def fetch(sql: str) -> list[asyncpg.Record]:
        connection = await connect_postgres(url.render_as_string(hide_password=False))
        try:
            return await connection.fetch(sql)
        finally:
            await connection.close()

    return lambda sql: asyncio.run(fetch(sql))
