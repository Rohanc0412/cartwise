"""Read-only database sessions. commerce-api owns the schema and is the one that writes."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

import asyncpg
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from search_api.settings import Settings

# What one hybrid search with all four filters uses at the same time: both sides of the search and
# of an extra one per filter. The default of 5 would open new connections every time.
POOL_SIZE = 10
# Longest wait for a new connection. The default of 60 seconds is longer than the storefront waits.
CONNECT_SECONDS = 3
# Longest wait for the end of a connection. It is enough to stop the statement that ran in it.
CLOSE_SECONDS = 0.5
# What Postgres answers while it stops or starts. Class 08 is for lost connections.
STOPPED = ("57P01", "57P02", "57P03")


class DatabaseUnavailableError(Exception):
    """No connection to Postgres could be opened."""


class Connection(asyncpg.Connection):
    """Closes fast after a timeout: SQLAlchemy would wait 2 seconds for a server that is frozen."""

    async def close(self, *, timeout: float | None = None) -> None:
        await super().close(
            timeout=CLOSE_SECONDS if timeout is None else min(timeout, CLOSE_SECONDS)
        )


def is_connection_lost(error: DBAPIError) -> bool:
    """Whether Postgres could not be reached, as opposed to an error in a statement."""
    state = getattr(error.orig, "sqlstate", None) or ""
    return error.connection_invalidated or state.startswith("08") or state in STOPPED


def _connect(dialect: Any, _record: Any, args: Any, options: Any) -> Any:  # noqa: ANN401
    """Open a connection; the driver raises only an OSError when it cannot reach Postgres."""
    try:
        return dialect.connect(*args, **options)
    except OSError as error:  # Also a timeout.
        raise DatabaseUnavailableError(repr(error)) from error


@asynccontextmanager
async def open_sessions(settings: Settings) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Yield a factory for sessions that share one connection pool."""
    engine = create_async_engine(
        settings.database_url,
        # The ping replaces connections that broke, for example because Postgres restarted.
        pool_pre_ping=True,
        pool_size=POOL_SIZE,
        pool_timeout=settings.db_pool_timeout_seconds,
        connect_args={
            "timeout": CONNECT_SECONDS,
            # The driver measures it, because a frozen Postgres cannot stop its own statements.
            "command_timeout": settings.db_command_timeout_seconds,
            "connection_class": Connection,
            "server_settings": {
                # Postgres then rejects every write, so a mistake here cannot change the catalog.
                "default_transaction_read_only": "on",
                # In milliseconds. Postgres stops a longer statement.
                "statement_timeout": str(settings.search_statement_timeout_ms),
                "hnsw.ef_search": str(settings.search_ef_search),
            },
        },
    )
    event.listen(engine.sync_engine, "do_connect", _connect)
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
