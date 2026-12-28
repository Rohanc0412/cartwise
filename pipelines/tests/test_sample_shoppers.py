"""Choosing the shoppers that a visitor can sign in as, on a catalog of a few rows."""

from pathlib import Path

import asyncpg
import pytest
from cartwise_pipelines.ingest.clean import clean_category
from cartwise_pipelines.ingest.files import CategoryFiles
from cartwise_pipelines.ingest.load import load_catalog
from cartwise_pipelines.sample_shoppers import DISPLAY_NAMES, fill_sample_shoppers

# Shoppers R0 to R7 have 10 reviews and more, NINE has 9. Every third review is of the category Lab,
# the others are all of Tools or all of Safety.
CATALOG = """
INSERT INTO categories (id, name, parent_id, path) VALUES
    (1, 'Industrial', NULL, 'Industrial'),
    (2, 'Tools', 1, 'Industrial > Tools'),
    (3, 'Drills', 2, 'Industrial > Tools > Drills'),
    (4, 'Safety', 1, 'Industrial > Safety'),
    (5, 'Lab', 1, 'Industrial > Lab');
INSERT INTO products (id, title, description, features, price, category_id, average_rating,
                      rating_count, created_at)
SELECT 'P' || n, 'Product', '', '[]', 1, (ARRAY[3, 4, 5])[n], 4, 1, now()
FROM generate_series(1, 3) n;
INSERT INTO shoppers (id) SELECT 'R' || n FROM generate_series(0, 7) n;
INSERT INTO shoppers (id) VALUES ('NINE');
INSERT INTO reviews (id, product_id, shopper_id, rating, title, text, timestamp, helpful_votes,
                     verified_purchase)
SELECT shopper * 100 + n,
    CASE WHEN n % 3 = 0 THEN 'P3' WHEN shopper % 2 = 0 THEN 'P1' ELSE 'P2' END,
    'R' || shopper, 5, '', '', now(), 0, true
FROM generate_series(0, 7) shopper, generate_series(1, 10 + shopper) n;
INSERT INTO reviews (id, product_id, shopper_id, rating, title, text, timestamp, helpful_votes,
                     verified_purchase)
SELECT 5000 + n, 'P1', 'NINE', 5, '', '', now(), 0, true FROM generate_series(1, 9) n;
"""


async def stored(database: asyncpg.Connection) -> list[asyncpg.Record]:
    return await database.fetch("SELECT * FROM sample_shoppers ORDER BY position")


async def test_the_shoppers_have_ten_reviews_and_varied_favorites(
    database: asyncpg.Connection,
) -> None:
    await database.execute(CATALOG)

    assert await fill_sample_shoppers(database) == 6

    rows = await stored(database)
    assert [row["position"] for row in rows] == [1, 2, 3, 4, 5, 6]
    assert [row["display_name"] for row in rows] == list(DISPLAY_NAMES)
    assert {row["shopper_id"] for row in rows} < {f"R{n}" for n in range(8)}
    for row in rows:
        # The category below the top one, because one top category holds nearly the whole catalog.
        favorite = "Tools" if int(row["shopper_id"][1]) % 2 == 0 else "Safety"
        assert row["top_categories"] == [favorite, "Lab"]
    # The favorites take turns, although a random choice could give six of one kind.
    favorites = [row["top_categories"][0] for row in rows]
    for first in (0, 2, 4):
        assert set(favorites[first : first + 2]) == {"Tools", "Safety"}


async def test_a_second_run_gives_the_same_rows(database: asyncpg.Connection) -> None:
    await database.execute(CATALOG)
    await fill_sample_shoppers(database)
    first = await stored(database)

    await fill_sample_shoppers(database)

    assert await stored(database) == first


async def test_the_shoppers_follow_the_catalog(
    database: asyncpg.Connection,
    raw_files: CategoryFiles,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await database.execute(CATALOG)
    await fill_sample_shoppers(database)
    clean_category(raw_files, tmp_path / "clean", cap=100, min_reviews=2)

    # The new catalog has none of the shoppers, and nobody with ten reviews.
    await load_catalog(database, tmp_path / "clean")
    assert await stored(database) == []

    assert await fill_sample_shoppers(database) == 0
    assert "too few shoppers" in caplog.text
