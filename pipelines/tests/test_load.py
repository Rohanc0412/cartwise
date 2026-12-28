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
from testcontainers.community.postgres import PostgresContainer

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


async def test_a_failed_load_changes_nothing(database: asyncpg.Connection, folder: Path) -> None:
    await load_catalog(database, folder)
    before = await snapshot(database)
    await database.execute(
        "CREATE TABLE orders (product_id text REFERENCES products);"
        "INSERT INTO orders VALUES ('D01')"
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
