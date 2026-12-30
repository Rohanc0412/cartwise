"""The migrations run on a real, empty Postgres and give the tables of the models."""

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from container_fixtures import migrate
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"

PRODUCT = (
    "INSERT INTO products (id, title, description, features, price, average_rating, rating_count,"
    " created_at) VALUES ('P1', 'Pad', '', '[]', 9.99, 4.5, 10, now())"
)


@pytest.fixture
def config(postgres_url: str) -> Iterator[Config]:
    config = Config(ALEMBIC_INI)
    config.attributes["url"] = postgres_url
    migrate(config)
    yield config
    command.downgrade(config, "base")


def execute(url: str, *statements: str) -> list[str]:
    """Run the statements in one transaction and return the first column of the last one."""

    async def run() -> list[str]:
        engine = create_async_engine(url, poolclass=NullPool)
        async with engine.begin() as connection:
            for statement in statements:
                result = await connection.execute(text(statement))
            return [str(row[0]) for row in result] if result.returns_rows else []

    return asyncio.run(run())


def test_migrations_match_the_models(config: Config) -> None:
    command.check(config)  # Raises when autogenerate would find a difference.


def test_the_new_column_has_statistics(config: Config, postgres_url: str) -> None:
    """Without them, Postgres does not use the vector index for semantic search."""
    command.downgrade(config, "0009")
    execute(postgres_url, PRODUCT)

    command.upgrade(config, "head")

    statistics = "SELECT null_frac FROM pg_stats WHERE attname = 'discontinued_at'"
    assert execute(postgres_url, statistics) == ["1.0"]


def test_downgrade_leaves_nothing_behind(config: Config, postgres_url: str) -> None:
    command.downgrade(config, "base")

    tables = execute(postgres_url, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    assert tables == ["alembic_version"]


def test_search_api_can_read_tables_into_memory(config: Config, postgres_url: str) -> None:
    del config
    assert execute(postgres_url, "SELECT pg_prewarm('products')") == ["0"]


def test_later_steps_have_their_indexes(config: Config, postgres_url: str) -> None:
    del config
    definitions = "\n".join(
        execute(postgres_url, "SELECT indexdef FROM pg_indexes WHERE schemaname = 'public'")
    )

    for index in (
        'reviews USING btree (product_id, "timestamp")',
        "reviews USING btree (product_id, rating)",
        'reviews USING btree (shopper_id, "timestamp")',
        "products USING btree (category_id)",
        "products USING btree (brand_id)",
        "categories USING btree (parent_id)",
        "bought_together USING btree (other_product_id)",
        "products USING gin (search_vector)",
        "products USING gin (title gin_trgm_ops)",
        "brands USING gin (name gin_trgm_ops)",
        "checkouts USING btree (status, expires_at)",
        "checkouts USING btree (session_hash) WHERE (status = 'created'::text)",
        "order_items USING btree (product_id)",
        "outbox_events USING btree (id) WHERE (published_at IS NULL)",
        "products USING hnsw (embedding vector_cosine_ops) WITH (m='16', ef_construction='64')",
    ):
        assert index in definitions


@pytest.mark.parametrize(
    ("statement", "constraint"),
    [
        ("INSERT INTO inventory VALUES ('P1', -1, 0, 1)", "available"),
        ("INSERT INTO inventory VALUES ('P1', 0, -1, 1)", "reserved"),
        ("INSERT INTO inventory VALUES ('P2', 1, 0, 1)", "product_id"),
        ("INSERT INTO product_images VALUES ('P2', 0, 'https://example.test')", "product_id"),
        ("INSERT INTO bought_together VALUES ('P1', 'P1')", "other_product"),
        ("UPDATE products SET price = NULL", "price"),
        ("UPDATE products SET title = NULL", "title"),
        ("UPDATE products SET price = -1", "price"),
        ("UPDATE products SET brand_id = 7", "brand_id"),
        ("UPDATE products SET category_id = 7", "category_id"),
        (
            "WITH c AS (INSERT INTO categories VALUES (1, 'A', NULL, 'A') RETURNING id)"
            " UPDATE products SET discontinued_at = now(), category_id = 1",
            "discontinued_is_unlisted",
        ),
    ],
)
def test_database_rejects_invalid_rows(
    config: Config, postgres_url: str, statement: str, constraint: str
) -> None:
    del config
    with pytest.raises(IntegrityError, match=constraint):
        execute(postgres_url, PRODUCT, statement)


def test_existing_stock_gets_its_adjustments(config: Config, postgres_url: str) -> None:
    command.downgrade(config, "0008")
    execute(
        postgres_url,
        PRODUCT,
        "INSERT INTO inventory VALUES ('P1', 7, 2, 1)",
        """INSERT INTO checkouts (id, session_hash, status, expires_at)
            SELECT gen_random_uuid(), status, status, now()
            FROM unnest(ARRAY['confirmed', 'created', 'released']) status""",
        """INSERT INTO holds (checkout_id, product_id, quantity, unit_price)
            SELECT id, 'P1', CASE status WHEN 'created' THEN 2 ELSE 3 END, 9.99 FROM checkouts""",
    )

    command.upgrade(config, "head")

    # 7 available, 2 reserved and 3 sold
    adjustments = "SELECT product_id || ' ' || delta || ' ' || reason FROM stock_adjustments"
    assert execute(postgres_url, adjustments) == ["P1 12 initial load"]


def test_existing_orders_have_no_email_and_no_photos(config: Config, postgres_url: str) -> None:
    command.downgrade(config, "0010")
    execute(
        postgres_url,
        PRODUCT,
        "INSERT INTO product_images VALUES ('P1', 0, 'https://example.test/pad.jpg')",
        """INSERT INTO checkouts (id, session_hash, status, expires_at)
            VALUES (gen_random_uuid(), '', 'confirmed', now())""",
        """INSERT INTO holds (checkout_id, product_id, quantity, unit_price)
            SELECT id, 'P1', 1, 9.99 FROM checkouts""",
        """INSERT INTO orders (id, checkout_id, session_hash, status, total, shipping_address)
            SELECT id, id, '', 'placed', 9.99, '{}' FROM checkouts""",
        """INSERT INTO order_items (order_id, hold_id, product_id, title, unit_price, quantity)
            SELECT checkout_id, id, product_id, 'Pad', unit_price, quantity FROM holds""",
    )

    command.upgrade(config, "head")

    assert execute(postgres_url, "SELECT email IS NULL FROM orders") == ["True"]
    assert execute(postgres_url, "SELECT image_url IS NULL FROM order_items") == ["True"]


SEARCH_VECTOR = "SELECT search_vector FROM products"


def test_existing_products_get_a_search_vector(config: Config, postgres_url: str) -> None:
    command.downgrade(config, "0002")
    execute(
        postgres_url,
        "INSERT INTO brands VALUES (1, 'Acme')",
        PRODUCT,
        """UPDATE products SET brand_id = 1, features = '["Soft grip", "Washable"]',
            description = 'For desks'""",
    )

    command.upgrade(config, "head")

    vector = execute(postgres_url, SEARCH_VECTOR)
    assert vector == ["'acm':2B 'desk':8 'grip':4C 'pad':1A 'soft':3C 'washabl':6C"]


@pytest.mark.parametrize(
    ("change", "word"),
    [
        ("UPDATE products SET title = 'Novel'", "'novel':1A"),
        ("UPDATE products SET description = 'Novel'", "'novel':3"),
        ("""UPDATE products SET features = '["Novel"]'""", "'novel':3C"),
        ("UPDATE products SET brand_id = 2", "'novel':2B"),
        ("UPDATE brands SET name = 'Novel Things' WHERE id = 1", "'novel':2B"),
        # The upsert of the loader.
        (
            "INSERT INTO brands VALUES (1, 'Novel Parts')"
            " ON CONFLICT (id) DO UPDATE SET name = excluded.name",
            "'novel':2B",
        ),
    ],
)
def test_the_search_vector_follows_every_change(
    config: Config, postgres_url: str, change: str, word: str
) -> None:
    del config
    execute(postgres_url, "INSERT INTO brands VALUES (1, 'Acme'), (2, 'Novel')", PRODUCT)
    execute(postgres_url, "UPDATE products SET brand_id = 1")
    assert execute(postgres_url, SEARCH_VECTOR) == ["'acm':2B 'pad':1A"]

    [vector] = execute(postgres_url, change, SEARCH_VECTOR)

    assert word in vector


def test_a_failed_build_of_the_vector_index_is_repeated(config: Config, postgres_url: str) -> None:
    command.downgrade(config, "0004")
    # A concurrent build that stops leaves an unusable index with this name behind.
    execute(postgres_url, "CREATE INDEX ix_products_embedding ON products (embedding_hash)")

    command.upgrade(config, "head")

    [definition] = execute(
        postgres_url,
        "SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_products_embedding'",
    )
    assert "USING hnsw" in definition
    assert execute(postgres_url, "SELECT bool_and(indisvalid) FROM pg_index") == ["True"]
