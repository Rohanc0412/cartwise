"""Connection to the database that .env names."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

from cartwise_pipelines.settings import DatabaseSettings


@asynccontextmanager
async def connect() -> AsyncIterator[asyncpg.Connection]:
    settings = DatabaseSettings()
    connection = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        database=settings.postgres_db,
    )
    try:
        yield connection
    finally:
        await connection.close()
