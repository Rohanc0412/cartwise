"""What all kinds of search share: the tables, the filters, the time limit and the results."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Literal

from cartwise_shared.embeddings import EMBEDDING
from pgvector.sqlalchemy import VECTOR
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    ARRAY,
    ColumnElement,
    DateTime,
    Integer,
    Numeric,
    Row,
    Select,
    Text,
    any_,
    column,
    literal,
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
    column("title", Text),
    column("price", Numeric(10, 2)),
    column("brand_id", Integer),
    column("category_id", Integer),
    column("average_rating", Numeric(2, 1)),
    column("rating_count", Integer),
    column("discontinued_at", DateTime(timezone=True)),
    column("search_vector", TSVECTOR),
    column("embedding", VECTOR(EMBEDDING.dimension)),
)
# Every search needs it: commerce-api keeps the other products only for their orders. It is not one
# of filter_conditions, because semantic search does not use its index for a search with filters.
FOR_SALE = PRODUCTS.c.discontinued_at.is_(None)
CATEGORIES = table(
    "categories", column("id", Integer), column("name", Text), column("parent_id", Integer)
)
BRANDS = table("brands", column("id", Integer), column("name", Text))
IMAGES = table(
    "product_images", column("product_id", Text), column("position", Integer), column("url", Text)
)

QUERY_CANCELED = "57014"  # The SQLSTATE of a statement that ran into statement_timeout.

type ProductOrder = Literal["price_asc", "price_desc", "rating"]
# The same orders as in commerce-api; the id makes them total, so pages never overlap.
ORDERS: dict[ProductOrder, tuple[ColumnElement[Any], ...]] = {
    "price_asc": (PRODUCTS.c.price, PRODUCTS.c.id),
    "price_desc": (PRODUCTS.c.price.desc(), PRODUCTS.c.id.desc()),
    "rating": (
        PRODUCTS.c.average_rating.desc(),
        PRODUCTS.c.rating_count.desc(),
        PRODUCTS.c.id.desc(),
    ),
}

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
class Hit:
    """A product that one kind of search found; the best one has rank 1."""

    product_id: str
    score: float
    rank: int


class SearchTimeout(Exception):  # noqa: N818
    """The search took longer than search_statement_timeout_ms, so Postgres stopped it."""


@contextmanager
def raise_search_timeout() -> Iterator[None]:
    """Turn the error of a statement that Postgres stopped into SearchTimeout."""
    try:
        yield
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) == QUERY_CANCELED:
            raise SearchTimeout("the search reached the statement timeout") from error
        raise


async def load_category_ids(session: AsyncSession, category_id: int) -> list[int]:
    """Return the ids of a category and all categories below it. Raise SearchTimeout like the
    searches do."""
    with raise_search_timeout():
        return list(await session.scalars(_subtree(category_id)))


async def filter_conditions(
    session: AsyncSession, filters: SearchFilters, category_ids: Sequence[int] | None = None
) -> list[ColumnElement[bool]]:
    """Return the conditions on PRODUCTS; none without filters.

    `category_ids` is the answer of load_category_ids, for a caller that searches several times.
    """
    conditions: list[ColumnElement[bool]] = []
    if filters.category_id is not None:
        # Loaded first, because Postgres cannot estimate how many products a recursive subquery
        # matches.
        if category_ids is None:
            category_ids = await load_category_ids(session, filters.category_id)
        conditions.append(
            PRODUCTS.c.category_id == any_(literal(list(category_ids), ARRAY(Integer)))
        )
    if filters.brand_id is not None:
        conditions.append(PRODUCTS.c.brand_id == filters.brand_id)
    if filters.min_price is not None:
        conditions.append(PRODUCTS.c.price >= filters.min_price)
    if filters.max_price is not None:
        conditions.append(PRODUCTS.c.price <= filters.max_price)
    if filters.min_rating is not None:
        conditions.append(PRODUCTS.c.average_rating >= filters.min_rating)
    return conditions


async def sort_products(
    session: AsyncSession, ids: Sequence[str], order: ProductOrder
) -> list[str]:
    """Return the ids in another order. Raise SearchTimeout like the searches do."""
    statement = (
        select(PRODUCTS.c.id)
        .where(PRODUCTS.c.id == any_(literal(list(ids), ARRAY(Text))))
        .order_by(*ORDERS[order])
    )
    with raise_search_timeout():
        return list(await session.scalars(statement))


async def load_products(session: AsyncSession, ids: Sequence[str]) -> dict[str, Row[Any]]:
    """Load what a result shows, by id. Raise SearchTimeout like the searches do."""
    if not ids:
        return {}
    first_image = (
        select(IMAGES.c.url)
        .where(IMAGES.c.product_id == PRODUCTS.c.id)
        .order_by(IMAGES.c.position)
        .limit(1)
        .scalar_subquery()
    )
    statement = select(
        PRODUCTS.c.id,
        PRODUCTS.c.title,
        PRODUCTS.c.price,
        PRODUCTS.c.average_rating,
        PRODUCTS.c.rating_count,
        first_image.label("image_url"),
    ).where(PRODUCTS.c.id == any_(literal(list(ids), ARRAY(Text))))
    with raise_search_timeout():
        return {row.id: row for row in await session.execute(statement)}


async def load_ranking_facts(session: AsyncSession, ids: Sequence[str]) -> dict[str, Row[Any]]:
    """Load what the ranking model needs, by id. Raise SearchTimeout like the searches do."""
    if not ids:
        return {}
    statement = (
        select(
            PRODUCTS.c.id,
            PRODUCTS.c.title,
            BRANDS.c.name.label("brand"),
            CATEGORIES.c.name.label("category"),
            PRODUCTS.c.price,
            PRODUCTS.c.average_rating,
            PRODUCTS.c.rating_count,
        )
        .outerjoin(BRANDS, BRANDS.c.id == PRODUCTS.c.brand_id)
        .outerjoin(CATEGORIES, CATEGORIES.c.id == PRODUCTS.c.category_id)
        .where(PRODUCTS.c.id == any_(literal(list(ids), ARRAY(Text))))
    )
    with raise_search_timeout():
        return {row.id: row for row in await session.execute(statement)}


def _subtree(category_id: int) -> Select[tuple[int]]:
    """Select the ids of a category and all categories below it."""
    tree = select(CATEGORIES.c.id).where(CATEGORIES.c.id == category_id).cte("tree", recursive=True)
    tree = tree.union_all(select(CATEGORIES.c.id).join(tree, CATEGORIES.c.parent_id == tree.c.id))
    return select(tree.c.id)
