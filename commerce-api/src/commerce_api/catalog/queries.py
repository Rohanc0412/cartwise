"""Database queries of the catalog."""

from collections import defaultdict
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter
from sqlalchemy import ARRAY, ColumnElement, Integer, Select, any_, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from commerce_api import models, pagination
from commerce_api.catalog.schemas import (
    Brand,
    CategoryNode,
    CategoryQuery,
    CategoryRef,
    CategoryTree,
    ProductDetail,
    ProductPage,
    ProductQuery,
    ProductSort,
    ProductSummary,
    RatingSummary,
    Review,
    ReviewPage,
    ReviewQuery,
    ReviewSort,
    StockStatus,
)
from commerce_api.models import Category, Inventory, Product, ProductImage
from commerce_api.pagination import Order, Text, Timestamp, fetch_page

LOW_STOCK_BELOW = 5

# Every query of products for shoppers needs it: the others are kept only for their orders.
FOR_SALE = Product.discontinued_at.is_(None)
# For a query that selects from products.
FIRST_IMAGE = (
    select(ProductImage.url)
    .where(ProductImage.product_id == Product.id)
    .order_by(ProductImage.position)
    .limit(1)
    .scalar_subquery()
)

type Price = Annotated[Decimal, Field(max_digits=10, decimal_places=2)]
type AverageRating = Annotated[Decimal, Field(max_digits=2, decimal_places=1)]

PRODUCT_ORDERS: dict[ProductSort, Order] = {
    "popularity": Order(
        sort="popularity",
        columns=(Product.rating_count.expression, Product.id.expression),
        cursor=TypeAdapter(tuple[Literal["popularity"], pagination.Integer, Text]),
    ),
    "price_asc": Order(
        sort="price_asc",
        columns=(Product.price.expression, Product.id.expression),
        cursor=TypeAdapter(tuple[Literal["price_asc"], Price, Text]),
        descending=False,
    ),
    "price_desc": Order(
        sort="price_desc",
        columns=(Product.price.expression, Product.id.expression),
        cursor=TypeAdapter(tuple[Literal["price_desc"], Price, Text]),
    ),
    "rating": Order(
        sort="rating",
        columns=(
            Product.average_rating.expression,
            Product.rating_count.expression,
            Product.id.expression,
        ),
        cursor=TypeAdapter(tuple[Literal["rating"], AverageRating, pagination.Integer, Text]),
    ),
}

_NEWEST: tuple[ColumnElement[Any], ...] = (
    models.Review.timestamp.expression,
    models.Review.id.expression,
)
REVIEW_ORDERS: dict[ReviewSort, Order] = {
    "newest": Order(
        sort="newest",
        columns=_NEWEST,
        cursor=TypeAdapter(tuple[Literal["newest"], Timestamp, pagination.BigInteger]),
    ),
    "most_helpful": Order(
        sort="most_helpful",
        columns=(models.Review.helpful_votes.expression, *_NEWEST),
        cursor=TypeAdapter(
            tuple[Literal["most_helpful"], pagination.Integer, Timestamp, pagination.BigInteger]
        ),
    ),
    "highest": Order(
        sort="highest",
        columns=(models.Review.rating.expression, *_NEWEST),
        cursor=TypeAdapter(
            tuple[
                Literal["highest"],
                Annotated[int, Field(ge=1, le=5)],
                Timestamp,
                pagination.BigInteger,
            ]
        ),
    ),
    # The minus sign puts few stars first, while the newest still come first among equals.
    "lowest": Order(
        sort="lowest",
        columns=(-models.Review.rating.expression, *_NEWEST),
        cursor=TypeAdapter(
            tuple[
                Literal["lowest"],
                Annotated[int, Field(ge=-5, le=-1)],
                Timestamp,
                pagination.BigInteger,
            ]
        ),
    ),
}


async def list_products(session: AsyncSession, query: ProductQuery) -> ProductPage:
    statement: Select[*tuple[Any, ...]] = (
        select(Product, models.Brand.name.label("brand_name"), FIRST_IMAGE.label("image_url"))
        .outerjoin(models.Brand, models.Brand.id == Product.brand_id)
        .where(FOR_SALE)
    )
    if query.category_id is not None:
        # Loaded first, because Postgres cannot estimate how many products a recursive subquery
        # matches, and would then walk a whole sort index for a small category.
        ids = list(await session.scalars(_subtree(query.category_id)))
        statement = statement.where(Product.category_id == any_(literal(ids, ARRAY(Integer))))
    if query.brand_id is not None:
        statement = statement.where(Product.brand_id == query.brand_id)
    if query.min_price is not None:
        statement = statement.where(Product.price >= query.min_price)
    if query.max_price is not None:
        statement = statement.where(Product.price <= query.max_price)
    if query.min_rating is not None:
        statement = statement.where(Product.average_rating >= query.min_rating)
    rows, next_cursor = await fetch_page(session, statement, PRODUCT_ORDERS[query.sort], query)
    items = [
        ProductSummary(
            id=row.Product.id,
            title=row.Product.title,
            price=row.Product.price,
            brand=_brand(row.Product.brand_id, row.brand_name),
            image_url=row.image_url,
            average_rating=float(row.Product.average_rating),
            rating_count=row.Product.rating_count,
        )
        for row in rows
    ]
    return ProductPage(items=items, next_cursor=next_cursor)


async def get_product(session: AsyncSession, product_id: str) -> ProductDetail | None:
    row = (
        await session.execute(
            select(Product, models.Brand.name, Inventory.available)
            .outerjoin(models.Brand, models.Brand.id == Product.brand_id)
            .outerjoin(Inventory, Inventory.product_id == Product.id)
            .where(Product.id == product_id, FOR_SALE)
        )
    ).one_or_none()
    if row is None:
        return None
    product, brand_name, available = row
    images = await session.scalars(
        select(ProductImage.url)
        .where(ProductImage.product_id == product_id)
        .order_by(ProductImage.position)
    )
    return ProductDetail(
        id=product.id,
        title=product.title,
        description=product.description,
        features=product.features,
        price=product.price,
        brand=_brand(product.brand_id, brand_name),
        category_path=await _category_path(session, product.category_id),
        images=list(images),
        rating_summary=await _rating_summary(session, product),
        stock_status=stock_status(available or 0),
    )


async def list_reviews(
    session: AsyncSession, product_id: str, query: ReviewQuery
) -> ReviewPage | None:
    """Return None when the product does not exist."""
    if await session.scalar(select(Product.id).where(Product.id == product_id, FOR_SALE)) is None:
        return None
    statement: Select[*tuple[Any, ...]] = select(models.Review).where(
        models.Review.product_id == product_id
    )
    if query.rating is not None:
        statement = statement.where(models.Review.rating == query.rating)
    rows, next_cursor = await fetch_page(session, statement, REVIEW_ORDERS[query.sort], query)
    return ReviewPage(
        items=[Review.model_validate(row.Review) for row in rows], next_cursor=next_cursor
    )


async def get_category_tree(session: AsyncSession, query: CategoryQuery) -> CategoryTree | None:
    """Return None when the parent category does not exist."""
    # Without FOR_SALE, because discontinued products have no category.
    counts = (
        select(Product.category_id, func.count().label("products"))
        .group_by(Product.category_id)
        .subquery()
    )
    rows = await session.execute(
        select(Category.id, Category.name, Category.parent_id, func.coalesce(counts.c.products, 0))
        .outerjoin(counts, counts.c.category_id == Category.id)
        .order_by(Category.id)
    )
    children: defaultdict[int | None, list[tuple[int, str, int]]] = defaultdict(list)
    ids: set[int | None] = {None}
    for category_id, name, parent_id, products in rows:
        ids.add(category_id)
        children[parent_id].append((category_id, name, products))
    if query.parent_id not in ids:
        return None

    def build(parent_id: int | None, level: int) -> list[CategoryNode]:
        nodes = []
        for category_id, name, products in sorted(children[parent_id], key=lambda row: row[1]):
            below = build(category_id, level + 1)  # Also needed for the count when it is cut.
            total = products + sum(node.product_count for node in below)
            nodes.append(
                CategoryNode(
                    id=category_id,
                    name=name,
                    product_count=total,
                    has_children=bool(below),
                    children=[] if level == query.depth else below,
                )
            )
        return nodes

    return CategoryTree(items=build(query.parent_id, 1))


def _subtree(category_id: int) -> Select[tuple[int]]:
    """Select the ids of a category and all categories below it."""
    tree = select(Category.id).where(Category.id == category_id).cte("tree", recursive=True)
    tree = tree.union_all(select(Category.id).join(tree, Category.parent_id == tree.c.id))
    return select(tree.c.id)


async def _category_path(session: AsyncSession, category_id: int | None) -> list[CategoryRef]:
    if category_id is None:
        return []
    columns = (Category.id, Category.name, Category.parent_id)
    path = (
        select(*columns, func.length(Category.path).label("length"))
        .where(Category.id == category_id)
        .cte("path", recursive=True)
    )
    path = path.union_all(
        select(*columns, func.length(Category.path)).join(path, Category.id == path.c.parent_id)
    )
    # The path of a category starts with the path of its parent, so it is always longer.
    rows = await session.execute(select(path.c.id, path.c.name).order_by(path.c.length))
    return [CategoryRef(id=row.id, name=row.name) for row in rows]


async def _rating_summary(session: AsyncSession, product: Product) -> RatingSummary:
    rows = await session.execute(
        select(models.Review.rating, func.count())
        .where(models.Review.product_id == product.id)
        .group_by(models.Review.rating)
    )
    counts = dict(rows.all())
    return RatingSummary(
        average=float(product.average_rating),
        rating_count=product.rating_count,
        review_count=sum(counts.values()),
        stars={
            "1": counts.get(1, 0),
            "2": counts.get(2, 0),
            "3": counts.get(3, 0),
            "4": counts.get(4, 0),
            "5": counts.get(5, 0),
        },
    )


def _brand(brand_id: int | None, name: str | None) -> Brand | None:
    return None if brand_id is None or name is None else Brand(id=brand_id, name=name)


def stock_status(available: int) -> StockStatus:
    if available <= 0:
        return "sold_out"
    return "low_stock" if available < LOW_STOCK_BELOW else "in_stock"
