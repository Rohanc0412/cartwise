"""Entry point of Alembic; it runs the migrations over an async connection."""

import asyncio
import logging

from alembic import context
from commerce_api.models import Base
from commerce_api.settings import Settings
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool


def run(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        # Migration 0005 leaves its transaction; this way that commits no other migration.
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    # Tests set the attribute to the address of their own database.
    url = context.config.attributes.get("url") or Settings().database_url
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(run)
    await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline mode is not supported; run the migrations against a database")

logging.basicConfig(format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("alembic").setLevel(logging.INFO)
asyncio.run(main())
