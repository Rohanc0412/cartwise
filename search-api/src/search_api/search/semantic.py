"""Semantic search: the products whose embedding is nearest to that of the query."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

from cartwise_shared.embeddings import EMBEDDING, EmbeddingConfig
from sqlalchemy import ColumnElement, and_, func, literal, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from search_api.search.keyword import ENGLISH
from search_api.search.products import (
    PRODUCTS,
    Hit,
    SearchFilters,
    filter_conditions,
    raise_search_timeout,
)
from search_api.search.query import Alternative

type Encode = Callable[[str], list[float]]
type EmbedQuery = Callable[[str], Awaitable[list[float]]]

QUERY_CACHE_SIZE = 1024  # About 12 KB each.
# Measured on an i9-14900HX: one query takes 8 ms with 4 threads, 15 ms with 1 and 11 ms with 8.
TORCH_THREADS = 4

# Settings of Postgres for the transaction of a search. db.py sets hnsw.ef_search.
SCAN_SETTINGS = {
    # The index knows nothing of the filters, so continue until enough products pass them. The
    # strict order would drop products that the scan finds late.
    "hnsw.iterative_scan": "relaxed_order",
    # A plan for any filter could use the index where reading the few matches is better.
    "plan_cache_mode": "force_custom_plan",
}
# With filters that match at most this many products, compare all of them with the query. The index
# scan gives up after 20,000 products, so it can miss matches, and here it is also slower.
EXACT_LIMIT = 10_000


async def semantic_search(
    session: AsyncSession,
    embedding: Sequence[float],
    filters: SearchFilters | None = None,
    limit: int = 100,
    exclude: Sequence[Alternative] = (),
) -> list[Hit]:
    """Return the products nearest to the embedding of a query; the score is the cosine similarity.

    `exclude` is the parsed query; products with the words that it excludes are left out, as in
    keyword search. Its "quotes" have no effect on the other words: only keyword search needs the
    exact phrase, here it is just part of the meaning of the query.

    Changes settings of Postgres until the transaction of the session ends. Raise SearchTimeout when
    a statement reaches the time limit. The transaction of the session has then failed, so roll it
    back or close the session.
    """
    with raise_search_timeout():
        await session.execute(
            select(*(func.set_config(name, value, True) for name, value in SCAN_SETTINGS.items()))
        )
        conditions = await filter_conditions(session, filters or SearchFilters())
        if any(term.excluded for terms in exclude for term in terms):
            conditions.append(_allowed(exclude))
        distance = PRODUCTS.c.embedding.cosine_distance(list(embedding))
        # The index only supports the plain distance, so adding zero keeps Postgres from using it.
        exact = bool(conditions) and await _match_few(session, conditions)
        order = distance + literal(0.0) if exact else distance
        rows = await session.execute(
            select(PRODUCTS.c.id, (1 - distance).label("similarity"))
            .where(PRODUCTS.c.embedding.is_not(None), *conditions)
            .order_by(order)
            .limit(limit)
        )
    # The relaxed order is only nearly sorted. Sorting by id as well makes ties deterministic.
    nearest = sorted(rows, key=lambda row: (-row.similarity, row.id))
    return [Hit(row.id, row.similarity, rank) for rank, row in enumerate(nearest, start=1)]


def _allowed(alternatives: Sequence[Alternative]) -> ColumnElement[bool]:
    """Return the condition that keyword search puts on a product which has all other words.

    With "or", one alternative without an excluded word is enough.
    """
    allowed = []
    for terms in alternatives:
        words = func.websearch_to_tsquery(
            ENGLISH, " ".join(f"-{term.text}" if term.excluded else term.text for term in terms)
        )
        excluded = [
            PRODUCTS.c.search_vector.bool_op("@@")(func.websearch_to_tsquery(ENGLISH, term.text))
            for term in terms
            if term.excluded
        ]
        # Postgres drops an alternative with only stop words, so it must not allow anything.
        allowed.append(and_(func.numnode(words) > 0, *(not_(match) for match in excluded)))
    return or_(*allowed)


async def _match_few(session: AsyncSession, conditions: Sequence[ColumnElement[bool]]) -> bool:
    some = select(PRODUCTS.c.id).where(*conditions).limit(EXACT_LIMIT + 1).subquery()
    matches = await session.scalar(select(func.count()).select_from(some))
    return (matches or 0) <= EXACT_LIMIT


@asynccontextmanager
async def open_embedder(
    load: Callable[[], Encode], cache_size: int = QUERY_CACHE_SIZE
) -> AsyncIterator[EmbedQuery]:
    """Load the model and yield a function that embeds a query, with a cache of recent queries.

    Everything runs in one thread of its own: the event loop stays free, the tokenizer is not safe
    to share, and equal queries at the same time are encoded only once.
    """
    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor(1, thread_name_prefix="embedder") as thread:
        encode = lru_cache(cache_size)(await loop.run_in_executor(thread, load))

        async def embed_query(query: str) -> list[float]:
            return await loop.run_in_executor(thread, encode, query)

        yield embed_query


def load_encoder(models_dir: Path, config: EmbeddingConfig = EMBEDDING) -> Encode:
    """Load the model that also embedded the products; download it if models_dir lacks it."""
    # Slow to import, and only needed here.
    import torch
    from sentence_transformers import SentenceTransformer

    def load(*, offline: bool) -> SentenceTransformer:
        return SentenceTransformer(
            config.model,
            revision=config.revision,
            cache_folder=str(models_dir),
            device="cpu",
            local_files_only=offline,
        )

    try:
        model = load(offline=True)
    except OSError:
        model = load(offline=False)
    model.max_seq_length = config.max_input_tokens
    torch.set_num_threads(TORCH_THREADS)

    def encode(query: str) -> list[float]:
        vector = model.encode(
            config.query_prefix + query,
            normalize_embeddings=config.normalized,
            show_progress_bar=False,
        )
        return [float(value) for value in vector]

    encode("warm up")  # The first text takes much longer than the next ones.
    return encode
