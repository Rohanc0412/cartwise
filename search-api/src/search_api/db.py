"""Read-only database sessions. commerce-api owns the schema and is the one that writes."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from search_api.settings import Settings

# What one hybrid search with all four filters uses at the same time: both sides of the search and
# of an extra one per filter. The default of 5 would open new connections every time.
POOL_SIZE = 10


@asynccontextmanager
async def open_sessions(settings: Settings) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Yield a factory for sessions that share one connection pool."""
    engine = create_async_engine(
        settings.database_url,
        # The ping replaces connections that broke, for example because Postgres restarted.
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        connect_args={
            "server_settings": {
                # Postgres then rejects every write, so a mistake here cannot change the catalog.
                "default_transaction_read_only": "on",
                # In milliseconds. Postgres stops a longer statement.
                "statement_timeout": str(settings.search_statement_timeout_ms),
                "hnsw.ef_search": str(settings.search_ef_search),
            }
        },
    )
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def open_connections(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Fill the pool, which otherwise opens each connection when a request first needs it."""
    async with AsyncExitStack() as stack:
        # All at the same time, because a returned connection would be used again.
        opened = [await stack.enter_async_context(sessions()) for _ in range(POOL_SIZE)]
        await asyncio.gather(*(session.execute(text("SELECT 1")) for session in opened))
