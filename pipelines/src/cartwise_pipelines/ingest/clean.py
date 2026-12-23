"""Clean one downloaded category and write it as one file per database table.

Kept are products with a title and a price that have at least MIN_REVIEWS reviews; of these, the
CATALOG_CAP products with the most reviews. The command writes nothing when the output already
matches the raw data and the settings.
"""

import argparse
import gzip
import hashlib
import html
import json
import logging
import os
import re
import sys
from collections import Counter, deque
from collections.abc import Iterable, Iterator, Sequence
from concurrent.futures import Future, ProcessPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import batched
from pathlib import Path
from typing import Any

from cartwise_pipelines.ingest.files import CategoryFiles, SourceVersion
from cartwise_pipelines.ingest.profile import parse_price
from cartwise_pipelines.ingest.tables import Manifest, Row, encode_row, table_file, write_lines
from cartwise_pipelines.logs import configure_logging
from cartwise_pipelines.settings import Settings

logger = logging.getLogger("ingest.clean")

# Increase it with every change of the rules, so that existing output is written again.
RULES_VERSION = 2

# Without MIN_REVIEWS, the catalog keeps at least this many products if the source has them.
WANTED_PRODUCTS = 100_000
REPORTED_MIN_REVIEWS = (1, 2, 3, 5, 10)

# Review lines per task of a worker process.
REVIEW_BATCH = 5000
WORKERS = min(4, os.cpu_count() or 1)

type Lines = Sequence[tuple[int, bytes]]
# The key that finds repeats, the product, the time in milliseconds, and the encoded row.
type CleanReview = tuple[bytes, str, int, bytes]

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

# Only known tags: titles hold names like "<Infinite Stratos>", and reviews hold "<3".
_BLOCK_TAGS = "blockquote|br|div|dd|dl|dt|h[1-6]|hr|li|ol|p|table|tbody|td|th|thead|tr|ul"
_INLINE_TAGS = (
    "a|abbr|b|big|center|cite|code|em|embed|font|i|iframe|img|input|ins|label|object|param|"
    "small|source|span|strike|strong|sub|sup|u|video"
)
_HIDDEN = re.compile(r"<(script|style)\b.*?</\1\s*>|<!--.*?-->", re.IGNORECASE | re.DOTALL)
# The last part is a tag that the source cut off, as in "<brCooking".
_BLOCK = re.compile(rf"</?(?:{_BLOCK_TAGS})(?:\s[^<>]*)?/?>|<(?-i:br(?=[A-Z]))", re.IGNORECASE)
_INLINE = re.compile(rf"</?(?:{_INLINE_TAGS})(?:\s[^<>]*)?/?>", re.IGNORECASE)


def clean_text(raw: str) -> str:
    """Return plain text without HTML; line breaks stay, with at most one empty line."""
    text = html.unescape(raw) if "&" in raw else raw
    if "<" in text:
        text = _INLINE.sub("", _BLOCK.sub("\n", _HIDDEN.sub("", text)))
    # Postgres cannot store NUL, and half a surrogate pair is not valid UTF-8.
    text = text.replace("\0", "").encode("utf-8", "ignore").decode()
    lines = (" ".join(line.split()) for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def clean_line(raw: str) -> str:
    """Return plain text without HTML on one line."""
    return " ".join(clean_text(raw).split())


class Brands:
    """Brands of all raw products, numbered by first use, so an id does not depend on the cap."""

    def __init__(self) -> None:
        self._ids: dict[str, int] = {}
        self._spellings: dict[int, Counter[str]] = {}

    def add(self, raw: str | None) -> int | None:
        name = clean_line(raw or "")
        if not name:
            return None
        brand_id = self._ids.setdefault(name.casefold(), len(self._ids) + 1)
        self._spellings.setdefault(brand_id, Counter())[name] += 1
        return brand_id

    def row(self, brand_id: int) -> Row:
        """The name is the most common spelling."""
        spellings = self._spellings[brand_id]
        return str(brand_id), min(spellings, key=lambda name: (-spellings[name], name))


class Categories:
    """The category tree of all raw products, numbered by first use; the first spelling counts."""

    def __init__(self) -> None:
        self._ids: dict[tuple[int | None, str], int] = {}
        self._nodes: dict[int, tuple[str, int | None, str]] = {}

    def add(self, raw: Sequence[str]) -> int | None:
        """Add a path from the root and return the id of its last category."""
        parent: int | None = None
        for name in filter(None, map(clean_line, raw)):
            key = (parent, name.casefold())
            if key not in self._ids:
                self._ids[key] = len(self._ids) + 1
                path = name if parent is None else f"{self._nodes[parent][2]} > {name}"
                self._nodes[self._ids[key]] = (name, parent, path)
            parent = self._ids[key]
        return parent

    def with_parents(self, category_ids: set[int]) -> set[int]:
        found: set[int] = set()
        for category_id in category_ids:
            node: int | None = category_id
            while node is not None and node not in found:
                found.add(node)
                node = self._nodes[node][1]
        return found

    def row(self, category_id: int) -> Row:
        name, parent, path = self._nodes[category_id]
        return str(category_id), name, None if parent is None else str(parent), path


class Product:
    """A raw product with a title and a price, and what its reviews tell about it."""

    def __init__(self, raw: dict[str, Any], title: str, price: str, images: list[str]) -> None:
        self.id: str = raw["parent_asin"]
        self.title = title
        self.price = price
        self.images = images
        self.description = "\n\n".join(filter(None, map(clean_text, raw["description"])))
        self.features = [line for line in map(clean_line, raw["features"]) if line]
        self.average_rating = f"{raw['average_rating']:.1f}"
        self.rating_count: int = raw["rating_number"]
        self.links: list[str] = raw.get("bought_together") or []
        self.brand_id: int | None = None
        self.category_id: int | None = None
        self.reviews = 0
        self.first_review_ms = sys.maxsize

    def row(self) -> Row:
        return (
            self.id,
            self.title,
            self.description,
            json.dumps(self.features, ensure_ascii=False),
            self.price,
            None if self.brand_id is None else str(self.brand_id),
            None if self.category_id is None else str(self.category_id),
            self.average_rating,
            str(self.rating_count),
            _iso(self.first_review_ms),
        )


def choose_min_reviews(review_counts: Iterable[int], wanted: int) -> int:
    """Return the largest minimum that keeps the wanted number of products, or 1 if none does."""
    ordered = sorted(review_counts, reverse=True)
    return max(1, ordered[wanted - 1]) if len(ordered) >= wanted else 1


def clean_category(
    files: CategoryFiles, folder: Path, *, cap: int, min_reviews: int | None, workers: int = 1
) -> Manifest:
    """Write the table files and the manifest of one category to the folder.

    Without min_reviews, choose_min_reviews gives the number.
    """
    folder.mkdir(parents=True, exist_ok=True)
    Manifest.path_in(folder).unlink(missing_ok=True)

    brands, categories = Brands(), Categories()
    candidates = _read_products(files.meta, brands, categories)
    logger.info("products read", extra={"with_title_and_price": len(candidates)})

    # Which products are kept is known only after all reviews, so they wait in a temporary file.
    waiting = folder / "reviews.tmp"
    _write_candidate_reviews(files.reviews, candidates, waiting, workers)
    review_counts = [product.reviews for product in candidates.values()]
    chosen = min_reviews or choose_min_reviews(review_counts, WANTED_PRODUCTS)
    ranked = sorted(
        (product for product in candidates.values() if product.reviews >= chosen),
        key=lambda product: (-product.reviews, product.id),
    )
    kept = {product.id: product for product in sorted(ranked[:cap], key=lambda p: p.id)}
    logger.info("reviews read", extra={"enough_reviews": len(ranked), "kept": len(kept)})

    brand_ids = {p.brand_id for p in kept.values() if p.brand_id is not None}
    category_ids = categories.with_parents(
        {p.category_id for p in kept.values() if p.category_id is not None}
    )
    images = (
        (product.id, str(position), url)
        for product in kept.values()
        for position, url in enumerate(product.images)
    )
    links = (
        (product.id, other)
        for product in kept.values()
        for other in sorted(set(product.links) - {product.id})
        if other in kept
    )
    shoppers: set[bytes] = set()
    rows = {
        "categories": map(encode_row, map(categories.row, sorted(category_ids))),
        "brands": map(encode_row, map(brands.row, sorted(brand_ids))),
        "products": (encode_row(product.row()) for product in kept.values()),
        "product_images": map(encode_row, images),
        "reviews": _kept_reviews(waiting, kept, shoppers),
        "bought_together": map(encode_row, links),
    }
    counts = {table: write_lines(table_file(folder, table), rows[table]) for table in rows}
    # Writing the reviews has filled the set.
    lines = (shopper + b"\n" for shopper in sorted(shoppers))
    counts["shoppers"] = write_lines(table_file(folder, "shoppers"), lines)
    waiting.unlink()
    manifest = Manifest(
        **_inputs(files, cap, min_reviews),
        min_reviews=chosen,
        products_by_min_reviews={
            least: sum(count >= least for count in review_counts) for least in REPORTED_MIN_REVIEWS
        },
        rows=counts,
    )
    manifest.save(folder)
    return manifest


def is_current(
    manifest: Manifest, files: CategoryFiles, *, cap: int, min_reviews: int | None
) -> bool:
    """Tell whether the manifest belongs to this raw data and these settings."""
    inputs = _inputs(files, cap, min_reviews)
    return None not in inputs["sources"].values() and all(
        getattr(manifest, name) == value for name, value in inputs.items()
    )


def _inputs(files: CategoryFiles, cap: int, min_reviews: int | None) -> dict[str, Any]:
    """The fields of the manifest that decide what the output is."""
    return {
        "rules_version": RULES_VERSION,
        "category": files.folder.name,
        "sources": {file.name: SourceVersion.load(file) for file in (files.meta, files.reviews)},
        "catalog_cap": cap,
        "min_reviews_setting": min_reviews,
    }


def format_report(manifest: Manifest) -> str:
    """Return the number of products per minimum of reviews, and which minimum was used."""
    lines = ["Products with a title, a price and at least N reviews", f"{'N':>6}  {'products':>9}"]
    lines += [f"{n:>6}  {count:>9,}" for n, count in manifest.products_by_min_reviews.items()]
    reason = f"the largest number that leaves {WANTED_PRODUCTS:,} products"
    if manifest.min_reviews_setting is not None:
        reason = "from the settings"
    elif (available := manifest.products_by_min_reviews[1]) < WANTED_PRODUCTS:
        reason = (
            f"even 1 review gives fewer than {WANTED_PRODUCTS:,} products;"
            f" {available:,} are all that the source has"
        )
    lines.append(f"MIN_REVIEWS = {manifest.min_reviews}: {reason}")
    lines.append(f"Catalog: {manifest.rows['products']:,} products (cap {manifest.catalog_cap:,})")
    return "\n".join(lines) + "\n"


def _read_products(meta: Path, brands: Brands, categories: Categories) -> dict[str, Product]:
    """Return products with a title and a price; the others still count for the ids."""
    products: dict[str, Product] = {}
    with gzip.open(meta, "rb") as lines:
        for line in lines:
            raw = json.loads(line)
            brand_id = brands.add(raw.get("store"))
            category_id = categories.add(raw.get("categories") or [])
            title = clean_line(raw.get("title") or "")
            price = f"{parse_price(raw.get('price')) or 0:.2f}"
            urls = (image.get("hi_res") or image.get("large") for image in raw.get("images") or [])
            images = list(dict.fromkeys(filter(None, urls)))
            if not title or price == "0.00":
                continue
            product = Product(raw, title, price, images)
            product.brand_id, product.category_id = brand_id, category_id
            products[product.id] = product
    return products


def _write_candidate_reviews(
    reviews: Path, products: dict[str, Product], output: Path, workers: int
) -> None:
    """Write the reviews of the products without exact repeats, and count them per product."""
    seen: set[bytes] = set()
    with gzip.open(reviews, "rb") as lines, output.open("wb") as out:
        # The line number is the id: the source has none, and it does not depend on the cap.
        batches = batched(enumerate(lines, start=1), REVIEW_BATCH)
        for batch in _clean_in_order(batches, frozenset(products), workers):
            for key, product_id, sent_ms, row in batch:
                if key in seen:
                    continue
                seen.add(key)
                product = products[product_id]
                product.reviews += 1
                product.first_review_ms = min(product.first_review_ms, sent_ms)
                out.write(row)


def _clean_in_order(
    batches: Iterable[Lines], product_ids: frozenset[str], workers: int
) -> Iterator[list[CleanReview]]:
    """Clean the batches in worker processes, and yield the results in the order of the input."""
    if workers == 1:
        yield from (_clean_reviews(batch, product_ids) for batch in batches)
        return
    with ProcessPoolExecutor(workers, initializer=_start_worker, initargs=(product_ids,)) as pool:
        running: deque[Future[list[CleanReview]]] = deque()
        for batch in batches:
            running.append(pool.submit(_clean_in_worker, batch))
            # Reading is faster than cleaning, so without a limit all lines would be in memory.
            if len(running) > 2 * workers:
                yield running.popleft().result()
        while running:
            yield running.popleft().result()


_worker_product_ids: frozenset[str] = frozenset()


def _start_worker(product_ids: frozenset[str]) -> None:
    """Send the ids once per process and not with every batch."""
    global _worker_product_ids
    _worker_product_ids = product_ids


def _clean_in_worker(batch: Lines) -> list[CleanReview]:
    return _clean_reviews(batch, _worker_product_ids)


def _clean_reviews(batch: Lines, product_ids: frozenset[str]) -> list[CleanReview]:
    """Return the cleaned reviews of the given products."""
    cleaned = []
    for number, line in batch:
        raw = json.loads(line)
        product_id = raw["parent_asin"]
        if product_id not in product_ids:
            continue
        shopper, sent_ms = raw["user_id"], raw["timestamp"]
        key = hashlib.blake2b(line.rstrip(), digest_size=8)
        row = (
            str(number),
            product_id,
            shopper,
            str(int(raw["rating"])),
            clean_line(raw["title"]),
            clean_text(raw["text"]),
            _iso(sent_ms),
            str(max(raw["helpful_vote"], 0)),
            "t" if raw["verified_purchase"] else "f",
        )
        cleaned.append((key.digest(), product_id, sent_ms, encode_row(row)))
    return cleaned


def _kept_reviews(waiting: Path, kept: dict[str, Product], shoppers: set[bytes]) -> Iterator[bytes]:
    """Yield the lines of the kept products and collect their shoppers."""
    product_ids = {product_id.encode() for product_id in kept}
    with waiting.open("rb") as lines:
        for line in lines:
            _, product_id, shopper, _ = line.split(b"\t", 3)
            if product_id in product_ids:
                shoppers.add(shopper)
                yield line


def _iso(milliseconds: int) -> str:
    # Integer arithmetic; a float number of seconds would not be exact.
    return (EPOCH + timedelta(milliseconds=milliseconds)).isoformat()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("category", nargs="?", help="default: INGEST_CATEGORY")
    args = parser.parse_args(argv)
    configure_logging()
    settings = Settings()
    category = args.category or settings.ingest_category
    cap, min_reviews = settings.catalog_cap, settings.min_reviews
    try:
        files = CategoryFiles(settings.ingest_raw_dir, category)
        folder = settings.ingest_clean_dir / category
        for file in (files.meta, files.reviews):
            if not file.exists():
                raise FileNotFoundError(f"{file} is missing; run make ingest-download first")
        manifest = Manifest.load(folder)
        if manifest and is_current(manifest, files, cap=cap, min_reviews=min_reviews):
            logger.info("already clean, skipped", extra={"folder": str(folder)})
        else:
            logger.info("cleaning", extra={"category": category, "cap": cap})
            manifest = clean_category(
                files, folder, cap=cap, min_reviews=min_reviews, workers=WORKERS
            )
            logger.info("clean files written", extra={"rows": manifest.rows})
    except (OSError, EOFError, ValueError) as error:
        logger.error(str(error))
        return 1
    sys.stdout.write(format_report(manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
