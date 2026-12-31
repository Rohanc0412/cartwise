"""Database sessions for the endpoints."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

import asyncpg
from fastapi import Depends, Request
from sqlalchemy import URL, event
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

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
async def open_sessions(
    url: URL, *, command_timeout: float | None = None, pool_timeout: float = 30
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Yield a factory for sessions that share one connection pool.

    A statement that takes longer than command_timeout seconds raises TimeoutError. The driver
    measures it, because a Postgres that is frozen cannot stop its own statements. A session that
    gets no free connection within pool_timeout seconds raises the TimeoutError of SQLAlchemy.
    """
    engine = create_async_engine(
        url,
        # The ping replaces connections that broke, for example because Postgres restarted.
        pool_pre_ping=True,
        pool_timeout=pool_timeout,
        connect_args={
            "timeout": CONNECT_SECONDS,
            "command_timeout": command_timeout,
            "connection_class": Connection,
        },
    )
    event.listen(engine.sync_engine, "do_connect", _connect)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield the session of one request; changes that are not committed are rolled back."""
    sessions: async_sessionmaker[AsyncSession] = request.app.state.sessions
    async with sessions() as session:
        yield session


type SessionDep = Annotated[AsyncSession, Depends(get_session)]
