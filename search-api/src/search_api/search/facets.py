"""Counts how many candidates of a search each filter value would leave."""

from collections import Counter
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Literal

from sqlalchemy import ARRAY, Integer, Row, Text, any_, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from search_api.search.products import (
    BRANDS,
    CATEGORIES,
    PRODUCTS,
    SearchFilters,
    raise_search_timeout,
)
from search_api.search.schemas import (
    BrandFacet,
    CategoryFacet,
    Facets,
    PriceFacet,
    RatingFacet,
)

type Facet = Literal["category", "brand", "price", "rating"]

BRAND_LIMIT = 20
CATEGORY_LIMIT = 20
# The lower end of each bucket. In the full catalog (104,853 products, median 17.75 dollars) the
# buckets hold 64.4%, 18.1%, 9.0%, 4.9% and 3.7% of the products.
PRICE_STEPS = (
    Decimal("0.00"),
    Decimal("25.00"),
    Decimal("50.00"),
    Decimal("100.00"),
    Decimal("200.00"),
)
RATING_STEPS = (4, 3, 2)
CENT = Decimal("0.01")

# The filters that each facet sets, and therefore ignores in its own counts.
OWN_FILTERS: dict[Facet, tuple[str, ...]] = {
    "category": ("category_id",),
    "brand": ("brand_id",),
    "price": ("min_price", "max_price"),
    "rating": ("min_rating",),
}


def filters_without_own(filters: SearchFilters) -> dict[Facet, SearchFilters]:
    """Return the other filters for each facet that has an active filter."""
    return {
        facet: filters.model_copy(update=dict.fromkeys(own))
        for facet, own in OWN_FILTERS.items()
        if any(getattr(filters, name) is not None for name in own)
    }


type FacetRow = Row[int | None, int | None, Decimal, Decimal]


async def load_facet_rows(session: AsyncSession, ids: Sequence[str]) -> Sequence[FacetRow]:
    """Load what the facets count. Raise SearchTimeout like the searches do."""
    if not ids:
        return []
    statement = select(
        PRODUCTS.c.category_id,
        PRODUCTS.c.brand_id,
        PRODUCTS.c.price,
        PRODUCTS.c.average_rating,
    ).where(PRODUCTS.c.id == any_(literal(list(ids), ARRAY(Text))))
    with raise_search_timeout():
        return (await session.execute(statement)).all()


async def count_facets(
    session: AsyncSession, found: Sequence[FacetRow], others: Mapping[Facet, Sequence[FacetRow]]
) -> Facets:
    """Count the products per filter value.

    `found` are the results of the search. A facet with an active filter needs an entry in
    `others`: the results without its own filter.

    Raise SearchTimeout when a statement reaches the time limit, like the searches do.
    """
    rows = {facet: others.get(facet, found) for facet in OWN_FILTERS}
    brand_counts = _brand_counts(rows["brand"])
    with raise_search_timeout():
        parents = await _load_categories(session, {row.category_id for row in rows["category"]})
        names = await _load_brand_names(session, brand_counts)
    return Facets(
        categories=_category_facet(rows["category"], parents),
        brands=_brand_facet(brand_counts, names),
        prices=_price_facet([row.price for row in rows["price"]]),
        ratings=[
            RatingFacet(
                min_rating=step, count=sum(row.average_rating >= step for row in rows["rating"])
            )
            for step in RATING_STEPS
        ],
    )


async def _load_categories(
    session: AsyncSession, ids: set[int | None]
) -> dict[int, tuple[str, int | None]]:
    """Return the name and parent of the categories and of all categories above them."""
    wanted = [category_id for category_id in ids if category_id is not None]
    if not wanted:
        return {}
    columns = (CATEGORIES.c.id, CATEGORIES.c.name, CATEGORIES.c.parent_id)
    tree = (
        select(*columns)
        .where(CATEGORIES.c.id == any_(literal(wanted, ARRAY(Integer))))
        .cte("above", recursive=True)
    )
    tree = tree.union(select(*columns).join(tree, CATEGORIES.c.id == tree.c.parent_id))
    rows = await session.execute(select(tree.c.id, tree.c.name, tree.c.parent_id))
    return {row.id: (row.name, row.parent_id) for row in rows}


async def _load_brand_names(session: AsyncSession, counts: Counter[int]) -> dict[int, str]:
    """Return the names of the brands that can be among the first BRAND_LIMIT."""
    if not counts:
        return {}
    # Equal counts are ordered by name, so all brands as frequent as the last one are needed.
    fewest = counts.most_common(BRAND_LIMIT)[-1][1]
    ids = [brand_id for brand_id, count in counts.items() if count >= fewest]
    rows = await session.execute(
        select(BRANDS.c.id, BRANDS.c.name).where(BRANDS.c.id == any_(literal(ids, ARRAY(Integer))))
    )
    return {row.id: row.name for row in rows}


def _brand_counts(rows: Sequence[FacetRow]) -> Counter[int]:
    return Counter(row.brand_id for row in rows if row.brand_id is not None)


def _brand_facet(counts: Counter[int], names: dict[int, str]) -> list[BrandFacet]:
    brands = [BrandFacet(id=id_, name=name, count=counts[id_]) for id_, name in names.items()]
    return sorted(brands, key=lambda brand: (-brand.count, brand.name))[:BRAND_LIMIT]


def _category_facet(
    rows: Sequence[FacetRow], categories: dict[int, tuple[str, int | None]]
) -> list[CategoryFacet]:
    """Count a product in its category and in all categories above it, as commerce-api does."""
    counts: Counter[int] = Counter()
    for category_id, count in Counter(row.category_id for row in rows).items():
        for above in _path(category_id, categories):
            counts[above] += count
    facet = [
        CategoryFacet(id=id_, name=categories[id_][0], parent_id=categories[id_][1], count=count)
        for id_, count in counts.items()
    ]
    # Upper categories come first among equals, so the parent of a listed category is listed too.
    return sorted(
        facet,
        key=lambda item: (-item.count, len(_path(item.id, categories)), item.name, item.id),
    )[:CATEGORY_LIMIT]


def _path(category_id: int | None, categories: dict[int, tuple[str, int | None]]) -> list[int]:
    """Return the category and all categories above it."""
    path = []
    while category_id is not None:
        path.append(category_id)
        category_id = categories[category_id][1]
    return path


def _price_facet(prices: Sequence[Decimal]) -> list[PriceFacet]:
    """Prices have whole cents, so a bucket that ends at 24.99 holds everything under 25."""
    ends = [step - CENT for step in PRICE_STEPS[1:]]
    return [
        PriceFacet(
            min_price=start or None,
            max_price=end,
            count=sum(start <= price and (end is None or price <= end) for price in prices),
        )
        for start, end in zip(PRICE_STEPS, [*ends, None], strict=True)
    ]
