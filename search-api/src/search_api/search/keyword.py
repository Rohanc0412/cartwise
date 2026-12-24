"""Keyword search with the full-text search of Postgres."""

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    ARRAY,
    ColumnElement,
    Integer,
    Numeric,
    Select,
    Text,
    any_,
    cast,
    column,
    func,
    literal,
    literal_column,
    select,
    table,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

# Only the columns that are used here; commerce-api owns the tables.
PRODUCTS = table(
    "products",
    column("id", Text),
    column("price", Numeric(10, 2)),
    column("brand_id", Integer),
    column("category_id", Integer),
    column("average_rating", Numeric(2, 1)),
    column("rating_count", Integer),
    column("search_vector", TSVECTOR),
)
CATEGORIES = table("categories", column("id", Integer), column("parent_id", Integer))

# The configuration that built search_vector.
ENGLISH: ColumnElement[str] = literal_column("'english'::regconfig")
# Divides the score by 1 + log(number of words), so long texts do not win by repeating a word.
LENGTH_NORMALIZATION: ColumnElement[int] = literal_column("1")

QUERY_CANCELED = "57014"  # The SQLSTATE of a statement that ran into statement_timeout.

type RowId = Annotated[int, Field(ge=1, lt=2**31)]
type PriceLimit = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]


class SearchFilters(BaseModel):
    """Which products a search may return; None does not filter."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    category_id: RowId | None = Field(None, description="Includes all categories below it")
    brand_id: RowId | None = None
    min_price: PriceLimit | None = None
    max_price: PriceLimit | None = None
    min_rating: Annotated[Decimal, Field(ge=0, le=5, decimal_places=2)] | None = None


@dataclass(frozen=True)
class KeywordHit:
    """A product that matches; the best one has rank 1."""

    product_id: str
    score: float
    rank: int


class SearchTimeout(Exception):  # noqa: N818
    """The search took longer than search_statement_timeout_ms, so Postgres stopped it."""


async def keyword_search(
    session: AsyncSession, query: str, filters: SearchFilters | None = None, limit: int = 100
) -> list[KeywordHit]:
    """Return the best matches of a query in the syntax of web search engines.

    All words must occur, "quotes" need the exact phrase, `or` allows either side, and -word
    excludes. A query without a word to look for finds nothing: an empty one, only stop words, or
    only exclusions, which would match almost every product.

    Raise SearchTimeout when a statement reaches the time limit. The transaction of the session has
    then failed, so roll it back or close the session.
    """
    try:
        parsed = await session.scalar(select(cast(func.websearch_to_tsquery(ENGLISH, query), Text)))
        if not _has_positive_term(parsed or ""):
            return []
        return await _search(session, query, filters or SearchFilters(), limit)
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) == QUERY_CANCELED:
            raise SearchTimeout("the search reached the statement timeout") from error
        raise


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
    session: AsyncSession, query: str, filters: SearchFilters, limit: int
) -> list[KeywordHit]:
    words = func.websearch_to_tsquery(ENGLISH, query)
    score = func.ts_rank_cd(PRODUCTS.c.search_vector, words, LENGTH_NORMALIZATION).label("score")
    statement = select(PRODUCTS.c.id, score).where(PRODUCTS.c.search_vector.bool_op("@@")(words))
    if filters.category_id is not None:
        # Loaded first, because Postgres cannot estimate how many products a recursive subquery
        # matches.
        ids = list(await session.scalars(_subtree(filters.category_id)))
        statement = statement.where(PRODUCTS.c.category_id == any_(literal(ids, ARRAY(Integer))))
    if filters.brand_id is not None:
        statement = statement.where(PRODUCTS.c.brand_id == filters.brand_id)
    if filters.min_price is not None:
        statement = statement.where(PRODUCTS.c.price >= filters.min_price)
    if filters.max_price is not None:
        statement = statement.where(PRODUCTS.c.price <= filters.max_price)
    if filters.min_rating is not None:
        statement = statement.where(PRODUCTS.c.average_rating >= filters.min_rating)
    statement = statement.order_by(
        score.desc(), PRODUCTS.c.rating_count.desc(), PRODUCTS.c.id
    ).limit(limit)
    rows = await session.execute(statement)
    return [KeywordHit(row.id, row.score, rank) for rank, row in enumerate(rows, start=1)]


def _subtree(category_id: int) -> Select[tuple[int]]:
    """Select the ids of a category and all categories below it."""
    tree = select(CATEGORIES.c.id).where(CATEGORIES.c.id == category_id).cte("tree", recursive=True)
    tree = tree.union_all(select(CATEGORIES.c.id).join(tree, CATEGORIES.c.parent_id == tree.c.id))
    return select(tree.c.id)
