"""Prepares the API in the background, so that the first search of a visitor is not a slow one.

The server listens meanwhile: /health answers, /ready says 503, and searches wait.
"""

import asyncio
import logging
import time
from dataclasses import replace
from http import HTTPStatus
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from search_api.cache import Cache
from search_api.db import open_connections
from search_api.errors import ApiError
from search_api.search.hybrid import Searcher
from search_api.search.products import SearchTimeout
from search_api.search.schemas import SearchQuery

logger = logging.getLogger(__name__)

# With filters the API also searches without each of them, so this runs the filtered and the
# unfiltered way of both the keyword and the semantic search.
WARM_UP_QUERY = SearchQuery(q="stainless steel", min_price=1, min_rating=2)
# Instead of the short limit of a search.
PREWARM_TIMEOUT_MS = 60_000
# pg_prewarm of a table leaves out its TOAST table, where Postgres stores large values: here most
# embeddings and search vectors.
PREWARM = """
    SELECT sum(pg_prewarm(relation))::bigint
    FROM (
        SELECT unnest(ARRAY[oid, reltoastrelid])::regclass AS relation
        FROM pg_class WHERE oid = 'products'::regclass
        UNION ALL VALUES
            ('ix_products_search_vector'::regclass), ('ix_products_embedding'::regclass)
    ) AS relations
"""
# On a busy machine a search can still reach the time limit. What it has read stays in the caches,
# so the next one gets further.
MAX_SEARCHES = 10
RETRY_SECONDS = 1.0


class NoCache(Cache):
    """Makes the warm-up run all statements, even when Redis has the answer."""

    def __init__(self) -> None:
        pass

    async def get(self, key: str) -> None: ...

    async def set(self, key: str, value: str) -> None: ...


class WarmUp:
    """Tells how far the preparation of the API is."""

    def __init__(self) -> None:
        self.ready = False
        self._failed = False
        self._usable = asyncio.Event()

    async def usable(self) -> None:
        """Wait until searches make sense. Raise ApiError when the models cannot be loaded.

        This also ends when a warm-up search fails: without Postgres, a search then fails at once
        instead of waiting for it.
        """
        await self._usable.wait()
        if self._failed:
            raise ApiError(
                HTTPStatus.SERVICE_UNAVAILABLE, "models_unavailable", "The models are not loaded"
            )

    def fail(self) -> None:
        """The models cannot be loaded, so the API never becomes ready."""
        self._failed = True
        self._usable.set()

    async def run(self, searcher: Searcher, query: SearchQuery | None, started: float) -> None:
        """Open the connections and search until that works; without a query, do neither."""
        models_seconds = time.perf_counter() - started
        prewarm_seconds, pages = 0.0, 0
        searches, complete = 0, True
        failed = False
        while query is not None:
            try:
                await open_connections(searcher.sessions)
                prewarm_started = time.perf_counter()
                pages = await _prewarm(searcher.sessions)
                prewarm_seconds = time.perf_counter() - prewarm_started
                searches, complete = await _search_until_complete(searcher, query)
                break
            except Exception as error:  # Whatever the cause, searches do not work yet.
                if not failed:  # Once, not every second.
                    logger.warning("warm-up failed, trying again", extra={"error": repr(error)})
                failed = True
                self._usable.set()
                await asyncio.sleep(RETRY_SECONDS)
        logger.info(
            "warm-up finished",
            extra={
                "seconds": round(time.perf_counter() - started, 2),
                "models_seconds": round(models_seconds, 2),
                "prewarm_seconds": round(prewarm_seconds, 2),
                "pages": pages,
                "searches": searches,
                "complete": complete,
            },
        )
        self.ready = True
        self._usable.set()


async def _prewarm(sessions: async_sessionmaker[AsyncSession]) -> int:
    """Read what every search can need into the memory of Postgres; return the number of pages.

    One search reads only the pages that its query needs. When the others are not in memory, for
    example after a restart of the machine, the first searches for other words reach the time limit.
    """
    async with sessions() as session:
        # Until the transaction ends.
        await session.execute(
            select(func.set_config("statement_timeout", str(PREWARM_TIMEOUT_MS), True))
        )
        # Straight to the driver: only it can replace db_command_timeout_seconds for one statement.
        connection = await (await session.connection()).get_raw_connection()
        driver: Any = connection.driver_connection
        # A little longer than the limit in Postgres, which then ends the statement itself.
        pages: int = await driver.fetchval(PREWARM, timeout=PREWARM_TIMEOUT_MS / 1000 + 5)
        return pages


async def _search_until_complete(searcher: Searcher, query: SearchQuery) -> tuple[int, bool]:
    """Return the number of searches, and whether the last one stayed within the time limits."""
    searcher = replace(searcher, cache=NoCache())
    # Without the ranking model, a reranked search is never complete.
    query = query.model_copy(update={"mode": "reranked" if searcher.ranker else "hybrid"})
    for number in range(1, MAX_SEARCHES + 1):
        try:
            if not (await searcher.search(query)).degraded:
                return number, True
        except SearchTimeout:
            pass
    return MAX_SEARCHES, False
