"""Runs the kinds of search that a mode needs and combines them into one ranking."""

import asyncio
import logging
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from search_api.search.fusion import rrf
from search_api.search.keyword import keyword_search
from search_api.search.products import Hit, SearchTimeout, load_products
from search_api.search.query import parse_query, wanted_text
from search_api.search.schemas import (
    Scores,
    SearchItem,
    SearchMode,
    SearchQuery,
    SearchResults,
    SideScore,
)
from search_api.search.semantic import EmbedQuery, semantic_search

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Searcher:
    """Answers search requests; holds what they share."""

    sessions: async_sessionmaker[AsyncSession]
    embed_query: EmbedQuery

    async def search(self, query: SearchQuery) -> SearchResults:
        """Raise SearchTimeout when no side answers in time, or loading the products takes long."""
        keyword: list[Hit] | None = None
        semantic: list[Hit] | None = None
        if query.mode == "keyword":
            keyword = await _in_time("keyword", query.mode, self._keyword(query))
        elif query.mode == "semantic":
            semantic = await _in_time("semantic", query.mode, self._semantic(query))
        else:
            keyword, semantic = await asyncio.gather(
                _in_time("keyword", query.mode, self._keyword(query)),
                _in_time("semantic", query.mode, self._semantic(query)),
            )
        if keyword is None and semantic is None:
            raise SearchTimeout("no search answered in time")
        degraded = query.mode == "hybrid" and (keyword is None or semantic is None)

        by_keyword = {hit.product_id: hit for hit in keyword or ()}
        by_semantic = {hit.product_id: hit for hit in semantic or ()}
        fused: dict[str, float] = {}
        if query.mode == "hybrid":
            fused = dict(rrf([list(by_keyword), list(by_semantic)]))
        ranking = list(fused or by_keyword or by_semantic)
        page = ranking[query.offset : query.offset + query.limit]
        async with self.sessions() as session:
            products = await load_products(session, page)

        items = []
        for product_id in page:
            product = products.get(product_id)
            if product is None:  # Deleted since the search.
                continue
            scores = None
            if query.debug:
                scores = Scores(
                    keyword=_side_score(by_keyword.get(product_id)),
                    semantic=_side_score(by_semantic.get(product_id)),
                    fused=fused.get(product_id),
                )
            items.append(
                SearchItem(
                    id=product_id,
                    title=product.title,
                    price=product.price,
                    image_url=product.image_url,
                    average_rating=float(product.average_rating),
                    rating_count=product.rating_count,
                    scores=scores,
                )
            )
        return SearchResults(items=items, degraded=degraded)

    # Each side has its own session: one connection runs only one statement at a time. Closing it
    # also rolls back the transaction that a timeout leaves failed.

    async def _keyword(self, query: SearchQuery) -> list[Hit]:
        async with self.sessions() as session:
            return await keyword_search(session, query.q, query)

    async def _semantic(self, query: SearchQuery) -> list[Hit]:
        text = wanted_text(query.q)
        if not text:  # Only exclusions, which find nothing in keyword search either.
            return []
        embedding = await self.embed_query(text)
        async with self.sessions() as session:
            return await semantic_search(session, embedding, query, exclude=parse_query(query.q))


async def _in_time(
    side: Literal["keyword", "semantic"], mode: SearchMode, search: Awaitable[list[Hit]]
) -> list[Hit] | None:
    """Return None and log a warning when the search takes too long."""
    try:
        return await search
    except SearchTimeout:
        logger.warning("search timed out", extra={"side": side, "mode": mode})
        return None


def _side_score(hit: Hit | None) -> SideScore | None:
    return None if hit is None else SideScore.model_validate(hit)
