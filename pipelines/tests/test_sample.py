"""How the sample is made, and the quality of the sample in git, loaded into an empty database."""

import re
from collections import Counter
from pathlib import Path

import asyncpg
import pytest
from cartwise_pipelines.ingest.clean import clean_category
from cartwise_pipelines.ingest.files import CategoryFiles
from cartwise_pipelines.ingest.load import load_catalog
from cartwise_pipelines.ingest.sample import write_sample
from cartwise_pipelines.ingest.tables import (
    TABLES,
    Manifest,
    Row,
    Table,
    read_rows,
    table_file,
)

SAMPLE = Path(__file__).parents[1] / "sample"

FOREIGN_KEYS = [
    ("categories", "parent_id", "categories"),
    ("products", "brand_id", "brands"),
    ("products", "category_id", "categories"),
    ("product_images", "product_id", "products"),
    ("reviews", "product_id", "products"),
    ("reviews", "shopper_id", "shoppers"),
    ("bought_together", "product_id", "products"),
    ("bought_together", "other_product_id", "products"),
    ("inventory", "product_id", "products"),
]


def _key(table: Table, row: Row) -> list[int | str]:
    """The primary key; numbers sort as numbers, as they do in the database."""
    cells = [cell or "" for cell in row[: table.key]]
    return [int(cell) if cell.isdecimal() else cell for cell in cells]


def test_sample_is_a_closed_part_of_the_catalog(raw_files: CategoryFiles, tmp_path: Path) -> None:
    clean, sample = tmp_path / "clean", tmp_path / "sample"
    clean_category(raw_files, clean, cap=100, min_reviews=2)

    manifest = write_sample(clean, sample, products=3, reviews_per_product=2, seed=1)

    rows = {}
    for table in TABLES:
        if table.file:
            rows[table.name] = list(read_rows(table_file(sample, table.name)))
            assert set(rows[table.name]) <= set(read_rows(table_file(clean, table.name)))
            assert rows[table.name] == sorted(rows[table.name], key=lambda row: _key(table, row))
            assert manifest.rows[table.name] == len(rows[table.name])
    products = {row[0] for row in rows["products"]}
    assert len(products) == 3
    assert Counter(row[1] for row in rows["reviews"]) == dict.fromkeys(products, 2)
    assert {row[0] for row in rows["shoppers"]} == {row[2] for row in rows["reviews"]}
    assert {row[0] for row in rows["brands"]} == {row[5] for row in rows["products"]} - {None}
    assert {cell for row in rows["bought_together"] for cell in row} <= products


def test_sample_is_the_same_each_time(raw_files: CategoryFiles, tmp_path: Path) -> None:
    clean_category(raw_files, tmp_path / "clean", cap=100, min_reviews=2)
    for name in ("a", "b"):
        write_sample(tmp_path / "clean", tmp_path / name, products=3, reviews_per_product=2, seed=1)

    first, second = (
        {file.name: file.read_bytes() for file in (tmp_path / name).iterdir()} for name in "ab"
    )
    assert first == second


def test_sample_cuts_long_reviews(
    raw_files: CategoryFiles, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cartwise_pipelines.ingest.sample.REVIEW_CHARACTERS", 11)
    clean_category(raw_files, tmp_path / "clean", cap=1, min_reviews=2)
    write_sample(tmp_path / "clean", tmp_path / "s", products=1, reviews_per_product=9, seed=1)

    texts = {row[0]: row[5] for row in read_rows(table_file(tmp_path / "s", "reviews"))}
    # Characters of the text, not of its escaped form in the file.
    assert texts["1"] == "I <3 it\n\nTa"
    assert texts["3"] == "Works."


def test_sample_has_no_times_of_a_run_or_download(raw_files: CategoryFiles, tmp_path: Path) -> None:
    clean_category(raw_files, tmp_path / "clean", cap=100, min_reviews=2)
    manifest = write_sample(
        tmp_path / "clean", tmp_path / "s", products=3, reviews_per_product=2, seed=1
    )
    assert [source and source.last_modified for source in manifest.sources.values()] == [None, None]


def test_sample_in_git_is_small() -> None:
    assert sum(file.stat().st_size for file in SAMPLE.iterdir()) < 5_000_000
    assert {file.suffix for file in SAMPLE.iterdir()} == {".zst", ".json"}


def test_sample_in_git_has_few_short_reviews() -> None:
    reviews = list(read_rows(table_file(SAMPLE, "reviews")))
    assert max(Counter(row[1] for row in reviews).values()) == 5
    assert max(len(row[5] or "") for row in reviews) == 500


async def test_sample_in_git_loads_cleanly(database: asyncpg.Connection) -> None:
    counts = await load_catalog(database, SAMPLE)

    manifest = Manifest.load(SAMPLE)
    assert manifest is not None
    assert counts == manifest.rows | {"inventory": 5000}
    assert counts["products"] == 5000

    async def count(condition: str) -> int:
        value = await database.fetchval(f"SELECT count(*) FROM {condition}")  # noqa: S608
        assert isinstance(value, int)
        return value

    assert await count("products WHERE title IS NULL OR title = ''") == 0
    assert await count("products WHERE price IS NULL OR price <= 0") == 0
    assert await count("inventory WHERE available < 0 OR reserved < 0") == 0
    assert 0.035 < await count("inventory WHERE available = 0") / 5000 < 0.065
    assert await count("products p WHERE NOT EXISTS (SELECT FROM reviews WHERE product_id = p.id)"
                       ) == 0  # fmt: skip
    for table, column, parent in FOREIGN_KEYS:
        orphans = (
            f"{table} t WHERE {column} IS NOT NULL"
            f" AND NOT EXISTS (SELECT FROM {parent} p WHERE p.id = t.{column})"
        )
        assert await count(orphans) == 0, (table, column)


@pytest.mark.parametrize("table", [table.name for table in TABLES if table.file])
def test_sample_in_git_has_no_html_leftovers(table: str) -> None:
    for row in read_rows(table_file(SAMPLE, table)):
        for cell in row:
            assert not re.search(r"<br\s*/?>|<br[A-Z]|</(?:p|b|i|li|ul|div)>", cell or "")
