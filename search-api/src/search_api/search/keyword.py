"""Keyword search with the full-text search of Postgres."""

import re
from collections.abc import Sequence

from sqlalchemy import ColumnElement, Text, cast, func, literal_column, select
from sqlalchemy.ext.asyncio import AsyncSession

from search_api.search.products import (
    FOR_SALE,
    PRODUCTS,
    Hit,
    SearchFilters,
    filter_conditions,
    raise_search_timeout,
)

# The configuration that built search_vector.
ENGLISH: ColumnElement[str] = literal_column("'english'::regconfig")
# Divides the score by 1 + log(number of words), so long texts do not win by repeating a word.
LENGTH_NORMALIZATION: ColumnElement[int] = literal_column("1")


async def keyword_search(
    session: AsyncSession,
    query: str,
    filters: SearchFilters | None = None,
    limit: int = 100,
    category_ids: Sequence[int] | None = None,
) -> list[Hit]:
    """Return the best matches of a query in the syntax of web search engines.

    All words must occur, "quotes" need the exact phrase, `or` allows either side, and -word
    excludes. A query without a word to look for finds nothing: an empty one, only stop words, or
    only exclusions, which would match almost every product.

    `category_ids` is described in filter_conditions.

    Raise SearchTimeout when a statement reaches the time limit. The transaction of the session has
    then failed, so roll it back or close the session.
    """
    with raise_search_timeout():
        parsed = await session.scalar(select(cast(func.websearch_to_tsquery(ENGLISH, query), Text)))
        if not _has_positive_term(parsed or ""):
            return []
        return await _search(session, query, filters or SearchFilters(), limit, category_ids)


def _has_positive_term(tsquery: str) -> bool:
    """Tell whether the text form of a tsquery, such as 'glove' & !'steel', has a word to find."""
    negated = [False]  # One entry for each open parenthesis.
    negate_next = False
    for token in re.findall(r"'(?:[^']|'')*'|[!()]", tsquery):
        if token == "!":  # noqa: S105
            negate_next = not negate_next
        elif token == ")":  # noqa: S105
            negated.pop()
        else:
            is_negated = negated[-1] != negate_next
            negate_next = False
            if token == "(":  # noqa: S105
                negated.append(is_negated)
            elif not is_negated:
                return True
    return False


async def _search(
    session: AsyncSession,
    query: str,
    filters: SearchFilters,
    limit: int,
    category_ids: Sequence[int] | None,
) -> list[Hit]:
    words = func.websearch_to_tsquery(ENGLISH, query)
    score = func.ts_rank_cd(PRODUCTS.c.search_vector, words, LENGTH_NORMALIZATION).label("score")
    statement = select(PRODUCTS.c.id, score).where(
        PRODUCTS.c.search_vector.bool_op("@@")(words),
        FOR_SALE,
        *await filter_conditions(session, filters, category_ids),
    )
    statement = statement.order_by(
        score.desc(), PRODUCTS.c.rating_count.desc(), PRODUCTS.c.id
    ).limit(limit)
    rows = await session.execute(statement)
    return [Hit(row.id, row.score, rank) for rank, row in enumerate(rows, start=1)]
