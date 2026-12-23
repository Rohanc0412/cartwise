"""Database sessions for the endpoints."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine


@asynccontextmanager
async def open_sessions(url: URL) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Yield a factory for sessions that share one connection pool."""
    # The ping replaces connections that broke, for example because Postgres restarted.
    engine = create_async_engine(url, pool_pre_ping=True)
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
