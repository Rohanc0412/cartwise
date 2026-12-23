import gzip
import json
from pathlib import Path

import pytest
from cartwise_pipelines.ingest.files import CategoryFiles, SourceVersion
from cartwise_pipelines.ingest.profile import Percentiles, Profile, build_profile, main, parse_price

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def raw_dir(tmp_path: Path) -> Path:
    """A raw data folder with the 20 products and 50 reviews of the category Tiny."""
    files = CategoryFiles(tmp_path, "Tiny")
    files.folder.mkdir()
    for file in (files.meta, files.reviews):
        file.write_bytes(gzip.compress((FIXTURES / file.stem).read_bytes()))
    version = SourceVersion(url="https://example.test", size=1, etag='"v1"', last_modified=None)
    version.save(files.meta)
    return tmp_path


def test_profile_of_the_fixture(raw_dir: Path) -> None:
    profile = build_profile(CategoryFiles(raw_dir, "Tiny"), "Tiny")

    assert profile.products == 20
    assert profile.reviews == 50
    assert profile.reviews_without_product == 2
    assert profile.percent_missing_title == 10.0  # One null, one blank.
    assert profile.percent_missing_price == 45.0  # Seven null, one dash, one zero.
    assert profile.price == Percentiles(p10=20, p50=60, p90=100)
    assert profile.percent_missing_categories == 20.0
    assert [(c.name, c.count, c.percent) for c in profile.top_categories] == [
        ("Video Games > PC > Games", 10, 50.0),
        ("Video Games > PC > Accessories", 6, 30.0),
    ]
    assert profile.percent_missing_brand == 25.0
    assert [(b.name, b.count) for b in profile.top_brands] == [("Nintendo", 8), ("Sony", 7)]
    # Four products have no reviews; they count as 0.
    assert profile.products_without_reviews == 4
    assert profile.reviews_per_product.p50 == 1
    assert profile.reviews_per_product.p90 == pytest.approx(2.8)
    assert profile.percent_with_images == 90.0
    assert profile.percent_with_bought_together == 5.0
    assert profile.sources["meta_Tiny.jsonl.gz"] is not None
    assert profile.sources["Tiny.jsonl.gz"] is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (58.0, 58.0),
        (7, 7.0),
        ("from 14.99", 14.99),
        ("$1,299.00", 1299.0),
        ("\u2014", None),
        ("", None),
        (0.0, None),
        (None, None),
    ],
)
def test_parse_price(raw: object, expected: float | None) -> None:
    assert parse_price(raw) == expected


def test_command_prints_the_report_and_writes_the_same_json_each_run(
    raw_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("INGEST_BASE_URL", "https://example.test")
    monkeypatch.setenv("INGEST_CATEGORY", "Tiny")
    monkeypatch.setenv("INGEST_RAW_DIR", str(raw_dir))
    output = CategoryFiles(raw_dir, "Tiny").profile

    assert main([]) == 0
    first = output.read_bytes()
    assert main(["Tiny"]) == 0

    assert output.read_bytes() == first
    assert Profile.model_validate(json.loads(first)).products == 20
    report = capsys.readouterr().out
    assert "Video Games > PC > Games" in report
    assert "45.0%" in report


def test_command_fails_when_the_data_is_not_downloaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INGEST_BASE_URL", "https://example.test")
    monkeypatch.setenv("INGEST_CATEGORY", "Tiny")
    monkeypatch.setenv("INGEST_RAW_DIR", str(tmp_path))

    assert main(["Tiny"]) == 1
