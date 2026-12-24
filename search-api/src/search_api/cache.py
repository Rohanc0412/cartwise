"""A cache in Redis that the API can do without."""

import hashlib
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from typing import Any

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from search_api.settings import Settings

logger = logging.getLogger(__name__)

TTL_SECONDS = 60
# Longest wait for Redis. Normally it answers within a millisecond.
REDIS_TIMEOUT_SECONDS = 0.25
# After a failure, requests do not try Redis for this time, so that only one of them has to wait.
PAUSE_SECONDS = 5.0


def cache_key(kind: str, **parts: Any) -> str:  # noqa: ANN401
    """Build a key from everything that the answer depends on.

    Raise the version when the format of a cached answer changes.
    """
    # As float, 25 and 25.00 are the same price.
    text = json.dumps(parts, sort_keys=True, default=float)
    return f"search-api:v1:{kind}:{hashlib.sha256(text.encode()).hexdigest()}"


def normalize_query(query: str) -> str:
    """Return the same text for queries that differ only in capitals and spaces.

    Neither full-text search, trigrams nor the embedding model see these differences. Excluded
    words stay in the text.
    """
    return " ".join(query.lower().split())


class Cache:
    """Keeps texts for TTL_SECONDS. While Redis fails, it is empty and logs warnings."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._paused_until = 0.0

    async def get(self, key: str) -> str | bytes | None:
        value: str | bytes | None = await self._attempt(self._redis.get, key)
        return value

    async def set(self, key: str, value: str) -> None:
        await self._attempt(self._redis.set, key, value, ex=TTL_SECONDS)

    async def _attempt(self, command: Any, *args: Any, **options: Any) -> Any:  # noqa: ANN401
        if time.monotonic() < self._paused_until:
            return None
        try:
            answer: Awaitable[Any] = command(*args, **options)
            return await answer
        except (RedisError, OSError) as error:
            self._paused_until = time.monotonic() + PAUSE_SECONDS
            logger.warning("cache unavailable", extra={"error": repr(error)})
            return None


@asynccontextmanager
async def open_cache(settings: Settings) -> AsyncIterator[Cache]:
    """Yield the cache; it connects on first use, so Redis may be down."""
    async with Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
        socket_timeout=REDIS_TIMEOUT_SECONDS,
        retry=Retry(NoBackoff(), retries=0),  # The default retries take many seconds.
    ) as redis:
        yield Cache(redis)
