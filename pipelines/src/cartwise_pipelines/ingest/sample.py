"""Write a small part of the clean catalog to pipelines/sample/, which is in git.

The products are a random choice, so prices, brands and categories look like the full catalog.
Each product keeps a random choice of its reviews: with all of them the files would be far too
large for git. The same clean files always give the same bytes.
"""

import argparse
import hashlib
import heapq
import logging
import random
import sys
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from zstandard import ZstdError

from cartwise_pipelines.ingest.tables import (
    Manifest,
    decode_row,
    encode_row,
    read_lines,
    table_file,
    write_lines,
)
from cartwise_pipelines.logs import configure_logging
from cartwise_pipelines.settings import Settings

logger = logging.getLogger("ingest.sample")

PRODUCTS = 5000
REVIEWS_PER_PRODUCT = 5
REVIEW_CHARACTERS = 500
COMPRESSION_LEVEL = 19
SEED = 20261223


def write_sample(
    clean: Path, folder: Path, *, products: int, reviews_per_product: int, seed: int
) -> Manifest:
    """Choose products and reviews, and write them with all rows that they refer to."""
    source = Manifest.load(clean)
    if source is None:
        raise FileNotFoundError(f"{clean} has no complete clean files; run make ingest-load first")
    folder.mkdir(parents=True, exist_ok=True)
    Manifest.path_in(folder).unlink(missing_ok=True)

    product_lines = list(_lines(clean, "products"))
    if len(product_lines) > products:
        product_lines = sorted(random.Random(seed).sample(product_lines, products))  # noqa: S311
    rows = [decode_row(line) for line in product_lines]
    product_ids = {_cell(line, 0) for line in product_lines}
    brand_ids = {(row[5] or "").encode() for row in rows}
    category_ids = {(row[6] or "").encode() for row in rows}
    # The ids of parents are smaller, so reading backwards finds each parent after its children.
    category_lines = []
    for line in reversed(list(_lines(clean, "categories"))):
        if _cell(line, 0) in category_ids:
            category_ids.add(_cell(line, 2))
            category_lines.append(line)
    review_lines = _choose_reviews(_lines(clean, "reviews"), product_ids, reviews_per_product, seed)
    shoppers = {_cell(line, 2) for line in review_lines}

    def where(table: str, keep: Callable[[bytes], bool]) -> Iterable[bytes]:
        return filter(keep, _lines(clean, table))

    tables = {
        "categories": reversed(category_lines),
        "brands": where("brands", lambda line: _cell(line, 0) in brand_ids),
        "products": product_lines,
        "product_images": where("product_images", lambda line: _cell(line, 0) in product_ids),
        "shoppers": where("shoppers", lambda line: line.rstrip(b"\n") in shoppers),
        "reviews": map(_cut_text, review_lines),
        "bought_together": where("bought_together", lambda line: set(line.split()) <= product_ids),
    }
    counts = {
        table: write_lines(table_file(folder, table), lines, level=COMPRESSION_LEVEL)
        for table, lines in tables.items()
    }
    # The etag names the version of the source; the time adds nothing to it.
    sources = {
        name: version and version.model_copy(update={"last_modified": None})
        for name, version in source.sources.items()
    }
    manifest = source.model_copy(
        update={
            "sources": sources,
            "sample_seed": seed,
            "sample_reviews_per_product": reviews_per_product,
            "sample_review_characters": REVIEW_CHARACTERS,
            "rows": counts,
        }
    )
    manifest.save(folder)
    return manifest


def _choose_reviews(
    lines: Iterable[bytes], product_ids: set[bytes], per_product: int, seed: int
) -> list[bytes]:
    """Return a random choice for each product, in the order of the review ids."""
    chosen: dict[bytes, list[tuple[bytes, int, bytes]]] = {key: [] for key in product_ids}
    for line in lines:
        review_id, product_id, _ = line.split(b"\t", 2)
        if product_id not in chosen:
            continue
        # A hash gives each review its random rank, whatever the order of the lines.
        rank = hashlib.blake2b(b"%d:%s" % (seed, review_id), digest_size=8).digest()
        heap = chosen[product_id]
        entry = (rank, int(review_id), line)
        if len(heap) < per_product:
            heapq.heappush(heap, entry)
        else:
            heapq.heappushpop(heap, entry)
    entries = (entry for heap in chosen.values() for entry in heap)
    return [line for _, _, line in sorted(entries, key=lambda entry: entry[1])]


def _cut_text(line: bytes) -> bytes:
    """Shorten the text of a review; decoding first keeps escapes and characters whole."""
    row = decode_row(line)
    return encode_row((*row[:5], (row[5] or "")[:REVIEW_CHARACTERS], *row[6:]))


def _lines(folder: Path, table: str) -> Iterator[bytes]:
    return read_lines(table_file(folder, table))


def _cell(line: bytes, index: int) -> bytes:
    return line.rstrip(b"\n").split(b"\t", index + 1)[index]


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    configure_logging()
    settings = Settings()
    folder = settings.ingest_sample_dir
    try:
        manifest = write_sample(
            settings.ingest_clean_dir / settings.ingest_category,
            folder,
            products=PRODUCTS,
            reviews_per_product=REVIEWS_PER_PRODUCT,
            seed=SEED,
        )
    except (OSError, ValueError, ZstdError) as error:
        logger.error(str(error))
        return 1
    size = sum(file.stat().st_size for file in folder.iterdir())
    logger.info("sample written", extra={"rows": manifest.rows, "mb": round(size / 1e6, 1)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
