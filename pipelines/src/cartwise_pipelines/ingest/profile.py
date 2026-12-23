"""Print a profile of one downloaded category and write it to profile.json.

Both files are read line by line. Only the prices and one review counter per product stay in
memory.
"""

import argparse
import gzip
import json
import logging
import math
import re
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from cartwise_pipelines.ingest.files import CategoryFiles, SourceVersion
from cartwise_pipelines.logs import configure_logging
from cartwise_pipelines.settings import Settings

logger = logging.getLogger("ingest.profile")

TOP = 15


class Percentiles(BaseModel):
    """Percentiles with linear interpolation; None when there are no values."""

    p10: float | None
    p50: float | None
    p90: float | None


class TopEntry(BaseModel):
    """A value, how many products have it, and their share of all products."""

    name: str
    count: int
    percent: float


class Profile(BaseModel):
    """What the raw data of one category contains."""

    category: str
    sources: dict[str, SourceVersion | None]
    products: int
    reviews: int
    reviews_without_product: int
    percent_missing_title: float
    percent_missing_price: float
    price: Percentiles
    percent_missing_categories: float
    top_categories: list[TopEntry]
    percent_missing_brand: float
    top_brands: list[TopEntry]
    products_without_reviews: int
    reviews_per_product: Percentiles
    percent_with_images: float
    percent_with_bought_together: float


def parse_price(raw: object) -> float | None:
    """Return the price in dollars; "from 14.99" gives 14.99, and zero or a dash gives None."""
    if isinstance(raw, str):
        match = re.search(r"\d[\d,]*(?:\.\d+)?", raw)
        raw = float(match[0].replace(",", "")) if match else None
    if isinstance(raw, int | float) and raw > 0:
        return float(raw)
    return None


def build_profile(files: CategoryFiles, category: str) -> Profile:
    """Read both files of a category once and summarize them."""
    products = missing_title = with_images = with_bought_together = 0
    prices: list[float] = []
    categories: Counter[str] = Counter()
    brands: Counter[str] = Counter()
    reviews_of: dict[str, int] = {}
    for product in _read_lines(files.meta):
        products += 1
        reviews_of[product["parent_asin"]] = 0
        missing_title += not (product.get("title") or "").strip()
        with_images += bool(product.get("images"))
        with_bought_together += bool(product.get("bought_together"))
        price = parse_price(product.get("price"))
        if price is not None:
            prices.append(price)
        if path := product.get("categories"):
            categories[" > ".join(path)] += 1
        # The store field holds the brand; details["Brand"] is empty for most products.
        if brand := (product.get("store") or "").strip():
            brands[brand] += 1

    reviews = reviews_without_product = 0
    for review in _read_lines(files.reviews):
        reviews += 1
        # asin is one variant, such as a color; the metadata is per parent_asin.
        parent = review["parent_asin"]
        if parent in reviews_of:
            reviews_of[parent] += 1
        else:
            reviews_without_product += 1

    review_counts = list(reviews_of.values())
    return Profile(
        category=category,
        sources={file.name: SourceVersion.load(file) for file in (files.meta, files.reviews)},
        products=products,
        reviews=reviews,
        reviews_without_product=reviews_without_product,
        percent_missing_title=_percent(missing_title, products),
        percent_missing_price=_percent(products - len(prices), products),
        price=_percentiles(prices),
        percent_missing_categories=_percent(products - categories.total(), products),
        top_categories=_top(categories, products),
        percent_missing_brand=_percent(products - brands.total(), products),
        top_brands=_top(brands, products),
        products_without_reviews=review_counts.count(0),
        reviews_per_product=_percentiles(review_counts),
        percent_with_images=_percent(with_images, products),
        percent_with_bought_together=_percent(with_bought_together, products),
    )


def _read_lines(file: Path) -> Iterator[dict[str, Any]]:
    with gzip.open(file, "rb") as lines:
        for line in lines:
            yield json.loads(line)


def _percent(part: int, whole: int) -> float:
    return round(100 * part / whole, 2) if whole else 0.0


def _percentiles(values: Sequence[float]) -> Percentiles:
    ordered = sorted(values)

    def at(fraction: float) -> float | None:
        if not ordered:
            return None
        position = (len(ordered) - 1) * fraction
        low, high = ordered[math.floor(position)], ordered[math.ceil(position)]
        return round(low + (high - low) * (position % 1), 2)

    return Percentiles(p10=at(0.1), p50=at(0.5), p90=at(0.9))


def _top(counter: Counter[str], products: int) -> list[TopEntry]:
    return [
        TopEntry(name=name, count=count, percent=_percent(count, products))
        for name, count in counter.most_common(TOP)
    ]


def format_report(profile: Profile) -> str:
    """Return the profile as text for the terminal."""
    price, per_product = profile.price, profile.reviews_per_product
    rows = [
        ("Products", f"{profile.products:,}"),
        ("Reviews", f"{profile.reviews:,}"),
        ("Reviews without a product", f"{profile.reviews_without_product:,}"),
        ("Missing title", f"{profile.percent_missing_title}%"),
        ("Missing price", f"{profile.percent_missing_price}%"),
        ("Price p10 / p50 / p90", f"{price.p10} / {price.p50} / {price.p90} USD"),
        ("Reviews per product p50 / p90", f"{per_product.p50} / {per_product.p90}"),
        ("Products without reviews", f"{profile.products_without_reviews:,}"),
        ("With images", f"{profile.percent_with_images}%"),
        ("With bought_together", f"{profile.percent_with_bought_together}%"),
        ("Missing categories", f"{profile.percent_missing_categories}%"),
        ("Missing brand", f"{profile.percent_missing_brand}%"),
    ]
    lines = [f"Profile of {profile.category}", *(f"  {name:<30} {value}" for name, value in rows)]
    for title, entries in (
        ("Top categories", profile.top_categories),
        ("Top brands (store field)", profile.top_brands),
    ):
        lines += ["", title]
        lines += [f"  {e.count:>8,}  {e.percent:>6.2f}%  {e.name}" for e in entries]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("category", nargs="?", help="default: INGEST_CATEGORY")
    args = parser.parse_args(argv)
    configure_logging()
    settings = Settings()
    category = args.category or settings.ingest_category
    try:
        files = CategoryFiles(settings.ingest_raw_dir, category)
        for file in (files.meta, files.reviews):
            if not file.exists():
                raise FileNotFoundError(f"{file} is missing; run make ingest-download first")
        logger.info("profiling", extra={"category": category})
        profile = build_profile(files, category)
    except (OSError, EOFError, ValueError) as error:
        logger.error(str(error))
        return 1
    files.profile.write_text(profile.model_dump_json(indent=2) + "\n", encoding="utf-8")
    # Names may hold characters that a Windows console code page cannot show.
    encoding = sys.stdout.encoding or "utf-8"
    sys.stdout.write(format_report(profile).encode(encoding, "replace").decode(encoding))
    logger.info("profile written", extra={"file": str(files.profile)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
