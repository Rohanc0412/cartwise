import gzip
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cartwise_pipelines.ingest.clean import (
    choose_min_reviews,
    clean_category,
    clean_line,
    clean_text,
    format_report,
    main,
)
from cartwise_pipelines.ingest.files import CategoryFiles, SourceVersion
from cartwise_pipelines.ingest.tables import Manifest, read_rows, table_file

Rows = list[tuple[str | None, ...]]


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "clean"


def rows(folder: Path, table: str) -> Rows:
    return list(read_rows(table_file(folder, table)))


def ids(folder: Path) -> set[str | None]:
    return {row[0] for row in rows(folder, "products")}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  a \n b ", "a\nb"),
        ("one<br /><br />two", "one\n\ntwo"),
        ("<ul><li>x</li><li>y</li></ul>", "x\n\ny"),
        ("<b>bold</b>ly", "boldly"),
        ("&lt;b&gt;bold&lt;/b&gt; &amp; more", "bold & more"),
        ("I &lt;3 it, 1 < 2 > 0", "I <3 it, 1 < 2 > 0"),
        ("Is <Infinite Stratos> 2", "Is <Infinite Stratos> 2"),
        ('<a href="x">link</a><script>alert(1)</script><!-- c -->', "link"),
        ("cooking.<brCooking Mama", "cooking.\nCooking Mama"),
        ("a medal <bronze, silver or gold>", "a medal <bronze, silver or gold>"),
        ("nul\0 and half a pair \ud83d", "nul and half a pair"),
        ("a\n\n\n\nb", "a\n\nb"),
    ],
)
def test_clean_text(raw: str, expected: str) -> None:
    assert clean_text(raw) == expected


def test_clean_line_has_no_line_breaks() -> None:
    assert clean_line(" a<br>b\n c ") == "a b c"


def test_only_products_with_title_price_and_enough_reviews_are_kept(
    raw_files: CategoryFiles, folder: Path
) -> None:
    manifest = clean_category(raw_files, folder, cap=100, min_reviews=2)

    # D12 has two reviews, but one is a copy of the other. D08 has no image and D09 no category.
    assert ids(folder) == {"D01", "D02", "D08", "D09", "D10", "D11", "D14"}
    assert {row[0]: row[6] for row in rows(folder, "products")}["D09"] is None
    assert manifest.rows["products"] == 7
    assert manifest.rows["reviews"] == 19


def test_reviews_that_differ_in_any_field_are_not_repeats(
    raw_files: CategoryFiles, folder: Path
) -> None:
    lines = gzip.decompress(raw_files.reviews.read_bytes()).splitlines()
    lines.append(lines[0].replace(b"Good", b"Bad"))
    raw_files.reviews.write_bytes(gzip.compress(b"\n".join(lines)))

    manifest = clean_category(raw_files, folder, cap=100, min_reviews=2)

    assert manifest.rows["reviews"] == 20


@pytest.mark.parametrize(
    ("counts", "expected"),
    [
        ([9, 7, 7, 1], 7),
        ([1, 7, 9, 7], 7),
        ([9, 7, 2], 2),
        ([9, 7], 1),
        ([5, 0, 0], 1),
        ([], 1),
    ],
)
def test_min_reviews_is_the_largest_that_gives_enough_products(
    counts: list[int], expected: int
) -> None:
    assert choose_min_reviews(counts, wanted=3) == expected


def test_automatic_min_reviews(
    raw_files: CategoryFiles, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    few = clean_category(raw_files, folder, cap=100, min_reviews=None)
    assert few.min_reviews == 1
    assert few.products_by_min_reviews == {1: 8, 2: 7, 3: 4, 5: 0, 10: 0}
    assert ids(folder) >= {"D12"}
    report = format_report(few)
    assert re.search(r"^ +2 +7$", report, re.MULTILINE)
    assert "even 1 review gives fewer than 100,000 products" in report

    monkeypatch.setattr("cartwise_pipelines.ingest.clean.WANTED_PRODUCTS", 4)
    enough = clean_category(raw_files, folder, cap=100, min_reviews=None)
    assert enough.min_reviews == 3
    assert ids(folder) == {"D01", "D02", "D08", "D09"}
    assert "fewer than" not in format_report(enough)


def test_cap_keeps_the_products_with_the_most_reviews(
    raw_files: CategoryFiles, folder: Path
) -> None:
    clean_category(raw_files, folder, cap=2, min_reviews=1)

    assert ids(folder) == {"D01", "D02"}
    assert {row[1] for row in rows(folder, "reviews")} == {"D01", "D02"}
    assert {row[0] for row in rows(folder, "shoppers")} == {f"U0{n}" for n in range(1, 6)}


def test_product_fields(raw_files: CategoryFiles, folder: Path) -> None:
    clean_category(raw_files, folder, cap=100, min_reviews=2)
    products = {row[0]: row for row in rows(folder, "products")}
    brands = {row[0]: row[1] for row in rows(folder, "brands")}
    categories = {row[0]: row[1:] for row in rows(folder, "categories")}

    _, title, description, features, price, brand, category, rating, count, created = products[
        "D01"
    ]
    assert title == "Pad's Best Grip"
    assert description == "Line one\nLine & two\n\nSecond\npart"
    assert json.loads(features or "") == ["Fast", "Costs < 5 & > 3"]
    assert (price, rating, count) == ("19.99", "4.7", "321")
    # The first review; the source has no date for a product.
    assert datetime.fromisoformat(created or "") == datetime(2017, 7, 14, 2, 40, 0, 123000, UTC)
    assert products["D02"][4] == "14.99"
    assert products["D14"][1] == "Is <Infinite Stratos> 2"

    # Spellings that differ only in case and spaces are one brand and one category.
    assert products["D02"][5:7] == products["D01"][5:7] == (brand, category)
    assert products["D14"][5] == brand
    assert set(brands.values()) == {"Nintendo", "SEGA"}
    assert brands[products["D10"][5]] == "SEGA"
    assert products["D11"][5] is None

    name, parent, path = categories[category]
    assert (name, path) == ("Games", "Video Games > PC > Games")
    name, parent, path = categories[parent]
    assert (name, path) == ("PC", "Video Games > PC")
    assert categories[parent] == ("Video Games", None, "Video Games")
    assert len(categories) == 4


def test_images_and_links(raw_files: CategoryFiles, folder: Path) -> None:
    clean_category(raw_files, folder, cap=100, min_reviews=2)

    images = [row for row in rows(folder, "product_images") if row[0] == "D01"]
    assert images == [
        ("D01", "0", "https://example.test/a-big.jpg"),
        ("D01", "1", "https://example.test/b.jpg"),
    ]
    # No link to itself, to a dropped product or to an unknown one.
    assert rows(folder, "bought_together") == [("D01", "D02"), ("D02", "D01")]


def test_review_fields(raw_files: CategoryFiles, folder: Path) -> None:
    clean_category(raw_files, folder, cap=100, min_reviews=2)
    reviews = {row[0]: row for row in rows(folder, "reviews")}

    # The id is the line number in the raw file, so it does not depend on the cap.
    assert reviews["1"] == (
        "1",
        "D01",
        "U01",
        "5",
        "Good & cheap",
        "I <3 it\n\nTab here, back\\slash\\n and \u3010unicode\u3011",
        "2017-07-14T02:40:00.123000+00:00",
        "7",
        "f",
    )
    assert "2" not in reviews
    empty = next(row for row in reviews.values() if row[1] == "D10" and row[3] == "1")
    assert empty[5] == ""
    assert empty[7] == "0"


def test_ids_do_not_depend_on_the_cap(raw_files: CategoryFiles, tmp_path: Path) -> None:
    clean_category(raw_files, tmp_path / "all", cap=100, min_reviews=1)
    clean_category(raw_files, tmp_path / "few", cap=1, min_reviews=1)

    for table in ("brands", "categories", "products", "reviews"):
        few = rows(tmp_path / "few", table)
        assert few
        assert set(few) <= set(rows(tmp_path / "all", table))


def test_same_input_gives_the_same_bytes(raw_files: CategoryFiles, tmp_path: Path) -> None:
    for name in ("a", "b"):
        clean_category(raw_files, tmp_path / name, cap=100, min_reviews=2)

    first, second = (
        {file.name: file.read_bytes() for file in (tmp_path / name).iterdir()} for name in "ab"
    )
    assert first == second


def test_worker_processes_give_the_same_files(
    raw_files: CategoryFiles, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cartwise_pipelines.ingest.clean.REVIEW_BATCH", 4)
    for workers in (1, 2):
        clean_category(raw_files, tmp_path / str(workers), cap=9, min_reviews=2, workers=workers)

    for file in (tmp_path / "1").iterdir():
        assert file.read_bytes() == (tmp_path / "2" / file.name).read_bytes()


def test_command_skips_the_work_until_an_input_changes(
    raw_files: CategoryFiles,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("INGEST_BASE_URL", "https://example.test")
    monkeypatch.setenv("INGEST_CATEGORY", "Dirty")
    monkeypatch.setenv("INGEST_RAW_DIR", str(raw_files.folder.parent))
    monkeypatch.setenv("INGEST_CLEAN_DIR", str(folder))
    monkeypatch.setenv("CATALOG_CAP", "3")
    monkeypatch.setenv("MIN_REVIEWS", "2")
    products = table_file(folder / "Dirty", "products")

    assert main([]) == 0
    assert len(rows(folder / "Dirty", "products")) == 3
    products.write_bytes(b"untouched")
    assert main([]) == 0
    assert products.read_bytes() == b"untouched"
    # The table is printed also when there is nothing to do.
    assert capsys.readouterr().out.count("at least N reviews") == 2

    monkeypatch.setenv("CATALOG_CAP", "2")
    assert main([]) == 0
    assert len(rows(folder / "Dirty", "products")) == 2

    # An empty value is the same as none: the number is chosen automatically.
    monkeypatch.setenv("MIN_REVIEWS", "")
    assert main([]) == 0
    manifest = Manifest.load(folder / "Dirty")
    assert manifest is not None
    assert (manifest.min_reviews_setting, manifest.min_reviews) == (None, 1)

    products.write_bytes(b"old")
    source = SourceVersion(url="https://example.test", size=2, etag='"v2"', last_modified=None)
    source.save(raw_files.meta)
    assert main([]) == 0
    assert len(rows(folder / "Dirty", "products")) == 2


def test_command_fails_without_raw_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INGEST_BASE_URL", "https://example.test")
    monkeypatch.setenv("INGEST_CATEGORY", "Dirty")
    monkeypatch.setenv("INGEST_RAW_DIR", str(tmp_path))
    monkeypatch.setenv("INGEST_CLEAN_DIR", str(tmp_path / "clean"))

    assert main([]) == 1
