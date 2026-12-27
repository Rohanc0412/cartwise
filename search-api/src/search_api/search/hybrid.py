"""Runs the kinds of search that a mode needs and combines them into one ranking."""

import asyncio
import logging
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from cartwise_shared.ranking import RERANK_DEPTH
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from search_api.cache import Cache, cache_key, normalize_query
from search_api.search.facets import (
    Facet,
    FacetRow,
    count_facets,
    filters_without_own,
    load_facet_rows,
)
from search_api.search.fusion import rrf
from search_api.search.keyword import keyword_search
from search_api.search.products import (
    Hit,
    SearchFilters,
    SearchTimeout,
    load_category_ids,
    load_products,
    load_ranking_facts,
    sort_products,
)
from search_api.search.query import parse_query, wanted_text
from search_api.search.rerank import Ranker, rerank
from search_api.search.schemas import (
    Facets,
    Scores,
    SearchItem,
    SearchMode,
    SearchQuery,
    SearchResults,
    SideScore,
)
from search_api.search.semantic import EmbedQuery, semantic_search

logger = logging.getLogger(__name__)

# The candidate set: the best 500 products of each side that pass the exclusions and all filters.
# Hybrid mode fuses both sides, so it has at most 1,000 candidates; keyword and semantic mode 500.
# Reranked mode has the candidates of hybrid mode, and reorders the first RERANK_DEPTH. The pages
# and `total` cover this set, or with a sort only its most relevant products. The filters apply
# inside the searches, so that a filter which does not fit the query still finds its products.
#
# A facet without an active filter counts over the same set. A facet with one counts over the
# candidates of another search without its own filter, so that its other values stay visible.
#
# So a count is a lower bound: choosing the value returns at least that many products, never fewer.
# The search with the new filter finds the counted products again, and others in the places of those
# that it leaves out, up to 500 per side.
#
# With 1,000 per side, searches with active filters took longer than the latency budget in
# docs/results.md.
CANDIDATES_PER_SIDE = 500


@dataclass(frozen=True)
class Candidates:
    """What one search found, before it is cut into pages."""

    by_keyword: Mapping[str, Hit]
    by_semantic: Mapping[str, Hit]
    fused: Mapping[str, float]  # Only in the modes hybrid and reranked.
    incomplete: bool  # One side of a hybrid search took too long.

    @property
    def ranking(self) -> list[str]:
        return list(self.fused or self.by_keyword or self.by_semantic)


@dataclass(frozen=True)
class Counted:
    """A search and what the facets count of it; None for what took too long."""

    found: Candidates | None
    rows: Sequence[FacetRow] | None


# The searches without the own filter of a facet.
type Others = dict[Facet, Counted]


@dataclass(frozen=True)
class Shared:
    """What all searches of one request need, computed once."""

    embedding: list[float] | None  # None if semantic search does not run or has no word to find.
    category_ids: list[int] | None  # The category of the filter and all below it.


@dataclass(frozen=True)
class Order:
    """The order in which a search shows its candidates."""

    ranking: Sequence[str]
    scores: Mapping[str, float]  # Of the ranking model, for the products that it saw.
    incomplete: bool = False  # The model or the sort should have run but did not.
    sort_depth: int | None = None  # Set when a sort left out all but this many products.


@dataclass(frozen=True)
class Searcher:
    """Answers search requests; holds what they share."""

    sessions: async_sessionmaker[AsyncSession]
    embed_query: EmbedQuery
    cache: Cache
    ranker: Ranker | None  # None if there is no usable model.
    sort_depth: int  # How many of the most relevant products a sort returns.

    async def search(self, query: SearchQuery) -> SearchResults:
        """Raise SearchTimeout when no side answers in time, or loading the products takes long."""
        filters = SearchFilters(
            **{name: getattr(query, name) for name in SearchFilters.model_fields}
        )
        key = cache_key(
            "facets",
            q=normalize_query(query.q),  # Contains the exclusions.
            # Reranking changes the order only, not what the facets count.
            mode="hybrid" if query.mode == "reranked" else query.mode,
            filters=filters.model_dump(),
        )
        cached = await self.cache.get(key)
        shared = await self._prepare(query, filters)
        others: Others = {}
        rows: Sequence[FacetRow] | None = None
        if cached:
            found = await self._find(query, filters, shared)
        else:
            main, others = await asyncio.gather(
                self._find_and_load(query, filters, shared),
                self._find_others(query, filters, shared),
            )
            found, rows = main.found, main.rows
        if found is None:
            raise SearchTimeout("no search answered in time")
        if cached and found.incomplete:
            # The cached counts are from a complete search and would be too high.
            cached = None
            rows, others = await asyncio.gather(
                self._load_rows(found), self._find_others(query, filters, shared)
            )

        if cached:
            items, order = await self._load_items(query, found)
            facets: Facets | None = Facets.model_validate_json(cached)
        else:
            (items, order), facets = await asyncio.gather(
                self._load_items(query, found), self._count(query, rows, others)
            )
        incomplete = found.incomplete or any(
            other.found and other.found.incomplete for other in others.values()
        )
        if facets and not cached and not incomplete:
            await self.cache.set(key, facets.model_dump_json())
        return SearchResults(
            items=items,
            total=len(order.ranking),
            sort_depth=order.sort_depth,
            facets=facets,
            degraded=incomplete or order.incomplete or facets is None,
        )

    async def _find(
        self, query: SearchQuery, filters: SearchFilters, shared: Shared
    ) -> Candidates | None:
        """Return None when no side answers in time."""
        keyword: list[Hit] | None = None
        semantic: list[Hit] | None = None
        if query.mode == "keyword":
            keyword = await _in_time("keyword", query.mode, self._keyword(query, filters, shared))
        elif query.mode == "semantic":
            semantic = await _in_time(
                "semantic", query.mode, self._semantic(query, filters, shared)
            )
        else:
            keyword, semantic = await asyncio.gather(
                _in_time("keyword", query.mode, self._keyword(query, filters, shared)),
                _in_time("semantic", query.mode, self._semantic(query, filters, shared)),
            )
        if keyword is None and semantic is None:
            return None
        by_keyword = {hit.product_id: hit for hit in keyword or ()}
        by_semantic = {hit.product_id: hit for hit in semantic or ()}
        hybrid = query.mode in ("hybrid", "reranked")
        return Candidates(
            by_keyword=by_keyword,
            by_semantic=by_semantic,
            fused=dict(rrf([list(by_keyword), list(by_semantic)])) if hybrid else {},
            incomplete=hybrid and (keyword is None or semantic is None),
        )

    async def _find_others(
        self, query: SearchQuery, filters: SearchFilters, shared: Shared
    ) -> Others:
        """Search again for each facet with an active filter, without that filter."""
        without_own = filters_without_own(filters)
        counted = await asyncio.gather(
            *(self._find_and_load(query, rest, shared) for rest in without_own.values())
        )
        return dict(zip(without_own, counted, strict=True))

    async def _find_and_load(
        self, query: SearchQuery, filters: SearchFilters, shared: Shared
    ) -> Counted:
        found = await self._find(query, filters, shared)
        return Counted(found, await self._load_rows(found) if found else None)

    async def _load_rows(self, found: Candidates) -> Sequence[FacetRow] | None:
        try:
            async with self.sessions() as session:
                return await load_facet_rows(session, found.ranking)
        except SearchTimeout:
            return None

    async def _load_items(
        self, query: SearchQuery, found: Candidates
    ) -> tuple[list[SearchItem], Order]:
        """Return the page and the order that it is from."""
        order = await self._order(query, found)
        return await self._load_page(query, found, order), order

    async def _order(self, query: SearchQuery, found: Candidates) -> Order:
        """Sort only the most relevant products and leave out the others: among all candidates,
        those that match loosely would often come first."""
        relevance = await self._order_by_relevance(query, found)
        if query.sort == "relevance":
            return relevance
        first = relevance.ranking[: self.sort_depth]
        sort_depth = self.sort_depth if len(relevance.ranking) > self.sort_depth else None
        try:
            async with self.sessions() as session:
                ordered = await sort_products(session, first, query.sort)
        except SearchTimeout:
            logger.warning("sorting timed out")
            # Left out here too, so that the total is the same on every page.
            return Order(first, relevance.scores, incomplete=True, sort_depth=sort_depth)
        # Products that were deleted since the search; _load_page leaves them out.
        deleted = set(first).difference(ordered)
        return Order(
            [*ordered, *deleted],
            relevance.scores,
            # The model only reorders the first RERANK_DEPTH. When all of them are sorted anyway,
            # the result is the same without it.
            incomplete=relevance.incomplete and self.sort_depth < RERANK_DEPTH,
            sort_depth=sort_depth,
        )

    async def _order_by_relevance(self, query: SearchQuery, found: Candidates) -> Order:
        ranking = found.ranking
        if query.mode != "reranked":
            return Order(ranking, {})
        if self.ranker is None:
            logger.warning("no ranking model, so hybrid order")
            return Order(ranking, {}, incomplete=True)
        first = ranking[:RERANK_DEPTH]
        try:
            async with self.sessions() as session:
                facts = await load_ranking_facts(session, first)
        except SearchTimeout:
            logger.warning("reranking timed out")
            return Order(ranking, {}, incomplete=True)
        scores = rerank(
            self.ranker,
            query.q,
            [product_id for product_id in first if product_id in facts],
            facts,
            found.by_keyword,
            found.by_semantic,
            found.fused,
        )
        # Products that were deleted since the search have no facts; _load_page leaves them out.
        deleted = [product_id for product_id in first if product_id not in facts]
        return Order([*scores, *deleted, *ranking[RERANK_DEPTH:]], scores)

    async def _load_page(
        self, query: SearchQuery, found: Candidates, order: Order
    ) -> list[SearchItem]:
        page = order.ranking[query.offset : query.offset + query.limit]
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
                    keyword=_side_score(found.by_keyword.get(product_id)),
                    semantic=_side_score(found.by_semantic.get(product_id)),
                    fused=found.fused.get(product_id),
                    reranked=order.scores.get(product_id),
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
        return items

    async def _count(
        self, query: SearchQuery, rows: Sequence[FacetRow] | None, others: Others
    ) -> Facets | None:
        """Return None and log a warning when anything that the facets need takes too long."""
        other_rows = {
            facet: other.rows for facet, other in others.items() if other.rows is not None
        }
        try:
            if rows is None or len(other_rows) < len(others):
                raise SearchTimeout("a search for the facets did not answer in time")
            async with self.sessions() as session:
                return await count_facets(session, rows, other_rows)
        except SearchTimeout:
            logger.warning("facets timed out", extra={"mode": query.mode})
            return None

    # Each side has its own session: one connection runs only one statement at a time. Closing it
    # also rolls back the transaction that a timeout leaves failed.

    async def _keyword(
        self, query: SearchQuery, filters: SearchFilters, shared: Shared
    ) -> list[Hit]:
        async with self.sessions() as session:
            return await keyword_search(
                session,
                query.q,
                filters,
                CANDIDATES_PER_SIDE,
                category_ids=shared.category_ids,
            )

    async def _semantic(
        self, query: SearchQuery, filters: SearchFilters, shared: Shared
    ) -> list[Hit]:
        if shared.embedding is None:
            return []
        async with self.sessions() as session:
            return await semantic_search(
                session,
                shared.embedding,
                filters,
                CANDIDATES_PER_SIDE,
                exclude=parse_query(query.q),
                category_ids=shared.category_ids,
            )

    async def _prepare(self, query: SearchQuery, filters: SearchFilters) -> Shared:
        """Embed the query before the searches start: next to them, the model waits for its turn to
        run Python and takes three times as long."""
        category_ids = None
        if filters.category_id is not None:
            async with self.sessions() as session:
                category_ids = await load_category_ids(session, filters.category_id)
        embedding = None
        # A query with only exclusions finds nothing, in keyword search either.
        if query.mode != "keyword" and (text := wanted_text(query.q)):
            embedding = await self.embed_query(text)
        return Shared(embedding, category_ids)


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
