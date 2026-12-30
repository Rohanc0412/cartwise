import asyncio
import gzip
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
from alembic.config import Config
from cartwise_pipelines.ingest.files import CategoryFiles, SourceVersion
from container_fixtures import connect_postgres, migrate
from testcontainers.community.postgres import PostgresContainer

FIXTURES = Path(__file__).parent / "fixtures"
ALEMBIC_INI = Path(__file__).parents[2] / "commerce-api" / "alembic.ini"


@pytest.fixture
def raw_files(tmp_path: Path) -> CategoryFiles:
    """The raw category Dirty: products and reviews with the defects of the real data."""
    files = CategoryFiles(tmp_path / "raw", "Dirty")
    files.folder.mkdir(parents=True)
    for file in (files.meta, files.reviews):
        file.write_bytes(gzip.compress((FIXTURES / file.stem).read_bytes()))
        SourceVersion(
            url=f"https://example.test/{file.name}",
            size=1,
            etag='"v1"',
            last_modified="Thu, 16 Jan 2025 22:40:53 GMT",
        ).save(file)
    return files


@pytest.fixture(scope="session")
def template_database(postgres: PostgresContainer) -> str:
    """The name of a database with the tables of commerce-api and no rows."""
    name = "catalog_template"

    async def create() -> None:
        connection = await connect_postgres(postgres.get_connection_url(driver=None))
        await connection.execute(f"CREATE DATABASE {name}")
        await connection.close()

    asyncio.run(create())
    server = postgres.get_connection_url(driver="asyncpg").rsplit("/", 1)[0]
    config = Config(ALEMBIC_INI)
    config.attributes["url"] = f"{server}/{name}"
    migrate(config)
    return name


@pytest.fixture
async def database(
    postgres: PostgresContainer, template_database: str
) -> AsyncIterator[asyncpg.Connection]:
    """A connection to a new database with empty tables."""
    server = postgres.get_connection_url(driver=None).rsplit("/", 1)[0]
    admin = await connect_postgres(f"{server}/postgres")
    await admin.execute(f"CREATE DATABASE catalog_copy TEMPLATE {template_database}")
    connection = await connect_postgres(f"{server}/catalog_copy")
    try:
        yield connection
    finally:
        await asyncio.wait_for(connection.close(), 10)
        await admin.execute("DROP DATABASE catalog_copy")
        await admin.close()
