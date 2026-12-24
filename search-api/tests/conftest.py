"""Databases with the schema of commerce-api, filled by the real loader."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from search_api.db import open_sessions
from search_api.settings import Settings
from search_catalog import CreateDatabase, embed, load, write_catalog
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncSession
from testcontainers.community.postgres import PostgresContainer

ALEMBIC_INI = Path(__file__).parents[2] / "commerce-api" / "alembic.ini"


@pytest.fixture(scope="session")
def create_database(postgres: PostgresContainer) -> CreateDatabase:
    """Create a database with the schema of commerce-api and load the files of a folder."""
    server = make_url(postgres.get_connection_url(driver=None))

    def create(name: str, folder: Path) -> Settings:
        async def execute() -> None:
            connection = await asyncpg.connect(server.render_as_string(hide_password=False))
            await connection.execute(f"CREATE DATABASE {name}")
            await connection.close()

        asyncio.run(execute())
        settings = Settings.model_validate(
            {
                "postgres_host": server.host,
                "postgres_port": server.port,
                "postgres_user": server.username,
                "postgres_password": server.password,
                "postgres_db": name,
            }
        )
        config = Config(ALEMBIC_INI)
        config.attributes["url"] = settings.database_url
        command.upgrade(config, "head")
        asyncio.run(load(settings, folder))
        return settings

    return create


@pytest.fixture(scope="session")
def catalog_settings(
    create_database: CreateDatabase, tmp_path_factory: pytest.TempPathFactory
) -> Settings:
    """Settings for a database with PRODUCTS and their embeddings, which no test changes."""
    settings = create_database(
        "search_catalog", write_catalog(tmp_path_factory.mktemp("s") / "clean")
    )
    asyncio.run(embed(settings))
    return settings


@pytest.fixture
async def session(catalog_settings: Settings) -> AsyncIterator[AsyncSession]:
    async with open_sessions(catalog_settings) as sessions, sessions() as session:
        yield session
