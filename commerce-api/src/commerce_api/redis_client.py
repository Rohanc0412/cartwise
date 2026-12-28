"""The Redis connection of the API."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from commerce_api.settings import Settings

TIMEOUT_SECONDS = 2


@asynccontextmanager
async def open_redis(settings: Settings) -> AsyncIterator[Redis]:
    """Yield a client with a connection pool; it connects when it is first used."""
    async with Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        decode_responses=True,
        socket_connect_timeout=TIMEOUT_SECONDS,
        socket_timeout=TIMEOUT_SECONDS,
        # Replaces a connection that broke. The default retries would hold a visitor for 25 seconds.
        retry=Retry(NoBackoff(), retries=1),
    ) as client:
        yield client
