import asyncio
import gzip
from collections.abc import Callable, Iterator
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from cartwise_pipelines.ingest.clean import clean_category
from cartwise_pipelines.ingest.files import CategoryFiles, SourceVersion
from cartwise_pipelines.ingest.load import load_catalog
from commerce_api.main import create_app
from commerce_api.settings import Settings
from fastapi.testclient import TestClient
from sqlalchemy import make_url
from testcontainers.community.postgres import PostgresContainer

ALEMBIC_INI = Path(__file__).parents[1] / "alembic.ini"
PIPELINE_FIXTURES = Path(__file__).parents[2] / "pipelines" / "tests" / "fixtures"

type Query = Callable[[str], list[asyncpg.Record]]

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
def postgres_url() -> Iterator[str]:
    """The URL of an empty Postgres of the same version as in docker-compose.yml."""
    with PostgresContainer("pgvector/pgvector:0.8.7-pg16", driver="asyncpg") as container:
        yield container.get_connection_url()


@pytest.fixture(scope="session")
def catalog_settings(postgres_url: str, tmp_path_factory: pytest.TempPathFactory) -> Settings:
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

    server = make_url(postgres_url).set(drivername="postgresql")
    catalog = server.set(database="catalog")

    async def create() -> None:
        connection = await asyncpg.connect(server.render_as_string(hide_password=False))
        await connection.execute("CREATE DATABASE catalog")
        await connection.close()

    async def load() -> None:
        connection = await asyncpg.connect(catalog.render_as_string(hide_password=False))
        await load_catalog(connection, folder / "clean")
        await connection.execute(ADJUST_FIXTURES)
        await connection.close()

    asyncio.run(create())
    config = Config(ALEMBIC_INI)
    config.attributes["url"] = catalog.set(drivername="postgresql+asyncpg")
    command.upgrade(config, "head")
    asyncio.run(load())
    return Settings.model_validate(
        {
            "postgres_host": catalog.host,
            "postgres_port": catalog.port,
            "postgres_user": catalog.username,
            "postgres_password": catalog.password,
            "postgres_db": catalog.database,
        }
    )


@pytest.fixture(scope="session")
def client(catalog_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(catalog_settings)) as client:
        yield client


@pytest.fixture(scope="session")
def query(catalog_settings: Settings) -> Query:
    """Run SQL on the catalog, to compare the answers of the API with the tables."""
    url = catalog_settings.database_url.set(drivername="postgresql")

    async def fetch(sql: str) -> list[asyncpg.Record]:
        connection = await asyncpg.connect(url.render_as_string(hide_password=False))
        try:
            return await connection.fetch(sql)
        finally:
            await connection.close()

    return lambda sql: asyncio.run(fetch(sql))
