import asyncio
import logging
from pathlib import Path

import asyncpg
import pytest
from cartwise_pipelines.ingest.clean import clean_category
from cartwise_pipelines.ingest.files import CategoryFiles
from cartwise_pipelines.ingest.load import load_catalog, main, starting_stock
from cartwise_pipelines.ingest.sample import write_sample
from cartwise_pipelines.ingest.tables import TABLES, table_file, write_lines
from container_fixtures import connect_postgres
from testcontainers.community.postgres import PostgresContainer

from scripts.invariants import find_violations

type Snapshot = dict[str, list[asyncpg.Record]]


async def snapshot(database: asyncpg.Connection) -> Snapshot:
    return {
        table.name: await database.fetch(
            f"SELECT * FROM {table.name} ORDER BY {', '.join(table.columns[: table.key])}"  # noqa: S608
        )
        for table in TABLES
    }


@pytest.fixture
def folder(raw_files: CategoryFiles, tmp_path: Path) -> Path:
    clean_category(raw_files, tmp_path / "clean", cap=100, min_reviews=2)
    return tmp_path / "clean"


async def test_rows_arrive_unchanged(database: asyncpg.Connection, folder: Path) -> None:
    counts = await load_catalog(database, folder, batch_rows=2)

    assert counts == {
        "categories": 4,
        "brands": 2,
        "products": 7,
        "product_images": 7,
        "shoppers": 9,
        "reviews": 19,
        "bought_together": 2,
        "inventory": 7,
    }
    review = await database.fetchrow("SELECT * FROM reviews WHERE id = 1")
    assert review is not None
    assert review["text"] == "I <3 it\n\nTab here, back\\slash\\n and \u3010unicode\u3011"
    assert review["verified_purchase"] is False
    features = await database.fetchval("SELECT features ->> 1 FROM products WHERE id = 'D01'")
    assert features == "Costs < 5 & > 3"


async def test_a_second_load_gives_the_same_rows(
    database: asyncpg.Connection, folder: Path
) -> None:
    await load_catalog(database, folder)
    first = await snapshot(database)
    await load_catalog(database, folder)

    assert await snapshot(database) == first


async def test_a_smaller_catalog_replaces_a_larger_one(
    database: asyncpg.Connection, folder: Path, raw_files: CategoryFiles, tmp_path: Path
) -> None:
    clean_category(raw_files, tmp_path / "few", cap=1, min_reviews=2)
    await load_catalog(database, folder)
    await database.execute("UPDATE products SET title = 'changed'")

    await load_catalog(database, tmp_path / "few")

    products = await database.fetch("SELECT id, title FROM products")
    assert [tuple(row) for row in products] == [("D01", "Pad's Best Grip")]
    assert await database.fetchval("SELECT count(*) FROM inventory") == 1


async def test_a_load_keeps_the_stock_of_existing_products(
    database: asyncpg.Connection, folder: Path
) -> None:
    await load_catalog(database, folder)
    await database.execute("UPDATE inventory SET available = 7, reserved = 2, version = 9")

    await load_catalog(database, folder)

    stock = await database.fetch("SELECT DISTINCT available, reserved, version FROM inventory")
    assert [tuple(row) for row in stock] == [(7, 2, 9)]


async def test_the_initial_stock_is_recorded_once(
    database: asyncpg.Connection, folder: Path, raw_files: CategoryFiles, tmp_path: Path
) -> None:
    clean_category(raw_files, tmp_path / "few", cap=1, min_reviews=2)
    # The second load adds products, the third changes nothing, the last removes products.
    for source, products in (
        (tmp_path / "few", 1),
        (folder, 7),
        (folder, 7),
        (tmp_path / "few", 1),
    ):
        await load_catalog(database, source)

        rows = await database.fetch("SELECT product_id, delta, reason FROM stock_adjustments")
        assert len(rows) == products
        assert {tuple(row) for row in rows} == {
            (product_id, starting_stock(product_id), "initial load") for product_id, _, _ in rows
        }


ORDER = """
INSERT INTO checkouts (id, session_hash, status, expires_at)
VALUES ('00000000-0000-0000-0000-000000000001', 'buyer', 'confirmed', now()),
    ('00000000-0000-0000-0000-000000000002', 'visitor', 'created', now() + interval '1 hour');
INSERT INTO holds (checkout_id, product_id, quantity, unit_price)
SELECT c.id, p.id, 2, p.price FROM checkouts c, products p WHERE p.id IN ('D01', $ordered$);
INSERT INTO holds (checkout_id, product_id, quantity, unit_price)
SELECT '00000000-0000-0000-0000-000000000002', id, 2, price FROM products
WHERE id NOT IN ('D01', $ordered$);
UPDATE inventory SET available = 100, reserved = 2;
UPDATE inventory SET available = 98 WHERE product_id IN ('D01', $ordered$);
UPDATE stock_adjustments SET delta = 102;
INSERT INTO orders
    (id, checkout_id, session_hash, shopper_id, status, total, shipping_address)
SELECT id, id, session_hash, (SELECT min(shopper_id) FROM reviews), 'placed', 10, '{}'
FROM checkouts WHERE status = 'confirmed';
INSERT INTO order_items (order_id, hold_id, product_id, title, unit_price, quantity)
SELECT h.checkout_id, h.id, h.product_id, p.title, h.unit_price, h.quantity
FROM holds h JOIN products p ON p.id = h.product_id JOIN orders o ON o.checkout_id = h.checkout_id;
"""


async def test_products_with_orders_are_discontinued_and_not_deleted(
    database: asyncpg.Connection, folder: Path, raw_files: CategoryFiles, tmp_path: Path
) -> None:
    clean_category(raw_files, tmp_path / "few", cap=1, min_reviews=2)
    await load_catalog(database, folder)
    ordered = await database.fetchval("SELECT max(id) FROM products")
    await database.execute(ORDER.replace("$ordered$", f"'{ordered}'"))
    items = await database.fetch("SELECT * FROM order_items ORDER BY id")
    orders = await database.fetch("SELECT * FROM orders")
    assert len(items) == 2
    assert await find_violations(database) == []

    # A discontinued product does not make the catalog bigger, so keep_bigger allows the second.
    for keep_bigger in (False, True):
        await load_catalog(database, tmp_path / "few", keep_bigger=keep_bigger)

        products = await database.fetch(
            "SELECT id, discontinued_at IS NOT NULL, brand_id, category_id FROM products"
            " WHERE id <> 'D01'"
        )
        assert [tuple(row) for row in products] == [(ordered, True, None, None)]
        assert await database.fetch("SELECT * FROM order_items ORDER BY id") == items
        assert await database.fetch("SELECT * FROM orders") == orders
        # The active checkout lost the products without an order; the stock still adds up.
        held = await database.fetch(
            "SELECT product_id FROM holds JOIN checkouts c ON c.id = checkout_id"
            " WHERE status = 'created' ORDER BY 1"
        )
        assert [row["product_id"] for row in held] == ["D01", ordered]
        assert await find_violations(database) == []

    await load_catalog(database, folder)
    returned = await database.fetch("SELECT id FROM products WHERE discontinued_at IS NOT NULL")
    assert returned == []
    assert await database.fetchval("SELECT count(*) FROM products") == 7
    assert (
        await database.fetchval("SELECT available FROM inventory WHERE product_id = $1", ordered)
        == 98
    )
    assert await find_violations(database) == []


async def test_the_database_refuses_to_delete_a_product_with_orders(
    database: asyncpg.Connection, folder: Path
) -> None:
    await load_catalog(database, folder)
    await database.execute(ORDER.replace("$ordered$", "'D01'"))
    await database.execute("DELETE FROM inventory; DELETE FROM reviews")
    await database.execute("DELETE FROM product_images; DELETE FROM bought_together")

    with pytest.raises(asyncpg.ForeignKeyViolationError, match="order_items"):
        await database.execute("DELETE FROM products WHERE id = 'D01'")


async def test_a_load_waits_for_an_order_in_progress(
    database: asyncpg.Connection,
    postgres: PostgresContainer,
    folder: Path,
    raw_files: CategoryFiles,
    tmp_path: Path,
) -> None:
    """Otherwise it would not see the order, and delete the stock of a product that it keeps."""
    clean_category(raw_files, tmp_path / "few", cap=1, min_reviews=2)
    await load_catalog(database, folder)
    ordered = await database.fetchval("SELECT max(id) FROM products")
    server = postgres.get_connection_url(driver=None).rsplit("/", 1)[0]
    buyer = await connect_postgres(f"{server}/catalog_copy")
    try:
        async with asyncio.TaskGroup() as tasks, buyer.transaction():
            await buyer.execute(ORDER.replace("$ordered$", f"'{ordered}'"))
            load = tasks.create_task(load_catalog(database, tmp_path / "few"))
            await asyncio.sleep(2)
            assert not load.done()
    finally:
        await buyer.close()

    assert await find_violations(database) == []
    assert await database.fetchval("SELECT count(*) FROM order_items") == 2


async def test_every_load_ends_with_new_statistics(
    database: asyncpg.Connection, folder: Path, raw_files: CategoryFiles, tmp_path: Path
) -> None:
    """With old ones, Postgres can sort all products instead of using the vector index."""
    clean_category(raw_files, tmp_path / "few", cap=1, min_reviews=2)
    changed = {table.name for table in TABLES} | {"stock_adjustments", "holds"}

    for source in (folder, tmp_path / "few"):
        sent: list[str] = []
        with database.query_logger(lambda query, sent=sent: sent.append(query.query)):
            await load_catalog(database, source)

        last_change = max(
            place
            for place, query in enumerate(sent)
            if query.lstrip().startswith(("INSERT", "UPDATE", "DELETE", "WITH", "COMMIT"))
        )
        after = {query for query in sent[last_change:] if query.startswith("ANALYZE ")}
        assert after == {f"ANALYZE {name}" for name in changed}

    row = await database.fetchrow(
        "SELECT (SELECT reltuples FROM pg_class WHERE oid = 'products'::regclass),"
        " (SELECT null_frac FROM pg_stats WHERE tablename = 'products'"
        " AND attname = 'discontinued_at')"
    )
    assert row is not None
    assert tuple(row) == (1, 1)


async def test_a_failed_load_changes_nothing(database: asyncpg.Connection, folder: Path) -> None:
    await load_catalog(database, folder)
    before = await snapshot(database)
    await database.execute(
        "CREATE TABLE wishes (product_id text REFERENCES products);"
        "INSERT INTO wishes VALUES ('D01')"
    )
    table_file(folder, "products").write_bytes(table_file(folder, "brands").read_bytes())

    with pytest.raises(asyncpg.PostgresError):
        await load_catalog(database, folder)

    assert await snapshot(database) == before


async def test_an_incomplete_file_is_not_loaded(database: asyncpg.Connection, folder: Path) -> None:
    write_lines(table_file(folder, "reviews"), [])

    with pytest.raises(ValueError, match="reviews"):
        await load_catalog(database, folder)

    assert await database.fetchval("SELECT count(*) FROM products") == 0


async def test_a_load_without_links_says_so(
    database: asyncpg.Connection,
    raw_files: CategoryFiles,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    clean_category(raw_files, tmp_path / "few", cap=1, min_reviews=2)

    await load_catalog(database, tmp_path / "few")

    assert "bought_together stays empty" in caplog.text


async def test_the_sample_replaces_a_bigger_catalog_only_with_force(
    database: asyncpg.Connection,
    postgres: PostgresContainer,
    folder: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sample = tmp_path / "sample"
    write_sample(folder, sample, products=3, reviews_per_product=2, seed=1)
    for name, value in {
        "INGEST_BASE_URL": "https://example.test",
        "INGEST_CATEGORY": "Dirty",
        "INGEST_SAMPLE_DIR": str(sample),
        "POSTGRES_HOST": postgres.get_container_host_ip(),
        "POSTGRES_PORT": str(postgres.get_exposed_port(5432)),
        "POSTGRES_USER": postgres.username,
        "POSTGRES_PASSWORD": postgres.password,
        "POSTGRES_DB": "catalog_copy",
    }.items():
        monkeypatch.setenv(name, value)
    await load_catalog(database, folder)
    before = await snapshot(database)

    # The command starts its own event loop, so it needs its own thread.
    assert await asyncio.to_thread(main, ["--sample"]) == 1
    assert "FORCE=1" in caplog.text
    assert await snapshot(database) == before

    assert await asyncio.to_thread(main, ["--sample", "--force"]) == 0
    assert await database.fetchval("SELECT count(*) FROM products") == 3
    # The same sample again is not a smaller catalog.
    assert await asyncio.to_thread(main, ["--sample"]) == 0


def test_starting_stock() -> None:
    stock = [starting_stock(f"P{n}") for n in range(20_000)]

    assert stock == [starting_stock(f"P{n}") for n in range(20_000)]
    assert min(stock) == 0
    assert max(stock) == 200
    assert 0.045 < stock.count(0) / len(stock) < 0.055
