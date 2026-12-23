"""The clean catalog as files: one <table>.tsv.zst per table, plus manifest.json.

The files use the text format of Postgres COPY, so they load without conversion. Every row is one
line, because the format writes line breaks inside a value as \\n.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from io import BufferedReader
from pathlib import Path

import zstandard
from pydantic import BaseModel, ValidationError

from cartwise_pipelines.ingest.files import SourceVersion

type Row = tuple[str | None, ...]


@dataclass(frozen=True)
class Table:
    """A table of commerce-api; the first `key` columns are its primary key."""

    name: str
    columns: tuple[str, ...]
    key: int = 1
    file: bool = True


# Parents come before the tables that refer to them.
TABLES = (
    Table("categories", ("id", "name", "parent_id", "path")),
    Table("brands", ("id", "name")),
    Table(
        "products",
        (
            "id",
            "title",
            "description",
            "features",
            "price",
            "brand_id",
            "category_id",
            "average_rating",
            "rating_count",
            "created_at",
        ),
    ),
    Table("product_images", ("product_id", "position", "url"), key=2),
    Table("shoppers", ("id",)),
    Table(
        "reviews",
        (
            "id",
            "product_id",
            "shopper_id",
            "rating",
            "title",
            "text",
            "timestamp",
            "helpful_votes",
            "verified_purchase",
        ),
    ),
    Table("bought_together", ("product_id", "other_product_id"), key=2),
    # The source has no stock; load.py creates it.
    Table("inventory", ("product_id", "available", "reserved", "version"), file=False),
)


class Manifest(BaseModel):
    """What a folder of table files holds and how it was made. It is written last."""

    rules_version: int
    category: str
    sources: dict[str, SourceVersion | None]
    catalog_cap: int
    # None when min_reviews was chosen automatically.
    min_reviews_setting: int | None
    min_reviews: int
    # How many products have a title, a price and at least this many reviews.
    products_by_min_reviews: dict[int, int]
    sample_seed: int | None = None
    sample_reviews_per_product: int | None = None
    sample_review_characters: int | None = None
    rows: dict[str, int]

    @staticmethod
    def path_in(folder: Path) -> Path:
        return folder / "manifest.json"

    @classmethod
    def load(cls, folder: Path) -> "Manifest | None":
        try:
            return cls.model_validate_json(cls.path_in(folder).read_bytes())
        except (FileNotFoundError, ValidationError):
            return None

    def save(self, folder: Path) -> None:
        text = self.model_dump_json(indent=2) + "\n"
        self.path_in(folder).write_text(text, encoding="utf-8", newline="\n")


def table_file(folder: Path, table: str) -> Path:
    return folder / f"{table}.tsv.zst"


_ESCAPES = str.maketrans({"\\": r"\\", "\t": r"\t", "\n": r"\n", "\r": r"\r"})
_UNESCAPED = {rb"\\": b"\\", rb"\t": b"\t", rb"\n": b"\n", rb"\r": b"\r"}


def encode_row(row: Row) -> bytes:
    """Return the row as one line."""
    cells = (r"\N" if cell is None else cell.translate(_ESCAPES) for cell in row)
    return ("\t".join(cells) + "\n").encode()


def decode_row(line: bytes) -> Row:
    return tuple(
        None
        if cell == rb"\N"
        else re.sub(rb"\\[\\tnr]", lambda match: _UNESCAPED[match[0]], cell).decode()
        for cell in line.removesuffix(b"\n").split(b"\t")
    )


def read_lines(file: Path) -> Iterator[bytes]:
    """Yield the encoded rows of a table file."""
    with zstandard.open(file, "rb") as raw, BufferedReader(raw, 1 << 20) as lines:
        yield from lines


def read_rows(file: Path) -> Iterator[Row]:
    yield from map(decode_row, read_lines(file))


def write_lines(file: Path, lines: Iterable[bytes], level: int = 1) -> int:
    """Write encoded rows and return how many there were; the same rows give the same bytes."""
    count = 0
    with zstandard.open(file, "wb", cctx=zstandard.ZstdCompressor(level=level)) as out:
        for line in lines:
            out.write(line)
            count += 1
    return count
