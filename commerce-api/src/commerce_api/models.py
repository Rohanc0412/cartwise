"""Tables of the catalog and the checkout. After a change here, add an Alembic migration."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Fixed constraint names, so that migrations can refer to them."""

    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {str: Text, datetime: DateTime(timezone=True)}  # noqa: RUF012


class Category(Base):
    """A node of the category tree; path holds all names from the root, joined with " > "."""

    __tablename__ = "categories"
    # Deferred: a bulk load may move a path from one id to another in one transaction.
    __table_args__ = (UniqueConstraint("path", deferrable=True, initially="DEFERRED"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str]
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"), index=True)
    path: Mapped[str]


class Brand(Base):
    __tablename__ = "brands"
    __table_args__ = (
        UniqueConstraint("name", deferrable=True, initially="DEFERRED"),
        Index(
            "ix_brands_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str]


class Product(Base):
    """A product; the id is the parent_asin of the source, which covers all variants."""

    __tablename__ = "products"
    # The indexes follow the ORDER BY of each sort in catalog/queries.py.
    __table_args__ = (
        CheckConstraint("price >= 0", name="price_not_negative"),
        Index("ix_products_popularity", text("rating_count DESC"), text("id DESC")),
        Index("ix_products_price", "price", "id"),  # Read backward for the highest price first.
        Index(
            "ix_products_rating",
            text("average_rating DESC"),
            text("rating_count DESC"),
            text("id DESC"),
        ),
        Index(
            "ix_products_category_popularity",
            "category_id",
            text("rating_count DESC"),
            text("id DESC"),
        ),
        Index("ix_products_search_vector", "search_vector", postgresql_using="gin"),
        Index(
            "ix_products_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
        Index(
            "ix_products_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_with={"m": 16, "ef_construction": 64},
        ),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    description: Mapped[str]
    features: Mapped[list[str]] = mapped_column(JSONB)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brands.id"), index=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"), index=True)
    # Both come from the source and count ratings without a text, so they differ from reviews.
    average_rating: Mapped[Decimal] = mapped_column(Numeric(2, 1))
    rating_count: Mapped[int]
    created_at: Mapped[datetime]
    # Triggers of migration 0003 fill it. Only search-api reads it, so it is not loaded here.
    search_vector: Mapped[str | None] = mapped_column(TSVECTOR, deferred=True)
    # make index fills both; the hash tells whether the vector still fits the text and the model.
    embedding: Mapped[list[float] | None] = mapped_column(VECTOR(384), deferred=True)
    embedding_hash: Mapped[str | None] = mapped_column(deferred=True)


class ProductImage(Base):
    __tablename__ = "product_images"

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), primary_key=True)
    position: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    url: Mapped[str]


class Shopper(Base):
    """A reviewer of the source."""

    __tablename__ = "shoppers"

    id: Mapped[str] = mapped_column(primary_key=True)


class SampleShopper(Base):
    """A shopper that a visitor can sign in as; make sample-shoppers fills the table."""

    __tablename__ = "sample_shoppers"

    position: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    shopper_id: Mapped[str] = mapped_column(
        ForeignKey("shoppers.id", ondelete="CASCADE"), unique=True
    )
    display_name: Mapped[str]
    top_categories: Mapped[list[str]] = mapped_column(ARRAY(Text))


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),
        Index(None, "product_id", "timestamp"),
        Index(None, "shopper_id", "timestamp"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"))
    shopper_id: Mapped[str] = mapped_column(ForeignKey("shoppers.id"))
    rating: Mapped[int] = mapped_column(SmallInteger)
    title: Mapped[str]
    text: Mapped[str]
    timestamp: Mapped[datetime]
    helpful_votes: Mapped[int]
    verified_purchase: Mapped[bool]


class BoughtTogether(Base):
    __tablename__ = "bought_together"
    __table_args__ = (CheckConstraint("product_id <> other_product_id", name="other_product"),)

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), primary_key=True)
    other_product_id: Mapped[str] = mapped_column(
        ForeignKey("products.id"), primary_key=True, index=True
    )


class Inventory(Base):
    """Stock of a product; version grows with every change."""

    __tablename__ = "inventory"
    __table_args__ = (
        CheckConstraint("available >= 0", name="available_not_negative"),
        CheckConstraint("reserved >= 0", name="reserved_not_negative"),
    )

    product_id: Mapped[str] = mapped_column(ForeignKey("products.id"), primary_key=True)
    available: Mapped[int]
    reserved: Mapped[int]
    version: Mapped[int]


class StockAdjustment(Base):
    """A change of the stock of a product that is not a reservation; the first is its initial stock.

    The sum for a product equals its available, reserved and sold units.
    """

    __tablename__ = "stock_adjustments"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    product_id: Mapped[str] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    delta: Mapped[int]
    reason: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Checkout(Base):
    """A checkout and the state of all its holds: created, confirmed, expired or released."""

    __tablename__ = "checkouts"
    __table_args__ = (
        CheckConstraint("status IN ('created', 'confirmed', 'expired', 'released')", name="status"),
        Index(None, "status", "expires_at"),
        Index(
            "uq_checkouts_active_session",
            "session_hash",
            unique=True,
            postgresql_where=text("status = 'created'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    # Of hash_session_id. The previous one is that before the last sign-in.
    session_hash: Mapped[str] = mapped_column(index=True)
    previous_session_hash: Mapped[str | None] = mapped_column(index=True)
    status: Mapped[str]
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Hold(Base):
    """Units of one product in a checkout, with the price that the order will charge."""

    __tablename__ = "holds"
    __table_args__ = (
        UniqueConstraint("checkout_id", "product_id"),
        # The highest MAX_UNITS_PER_PRODUCT; see settings.py.
        CheckConstraint("quantity BETWEEN 1 AND 5", name="quantity_range"),
        CheckConstraint("unit_price >= 0", name="unit_price_not_negative"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    checkout_id: Mapped[UUID] = mapped_column(ForeignKey("checkouts.id"))
    product_id: Mapped[str] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    quantity: Mapped[int]
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
