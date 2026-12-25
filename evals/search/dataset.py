"""Files and types that the steps of the search evaluation share."""

import json
import os
from collections.abc import Iterable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

import asyncpg
from pydantic import BaseModel, ConfigDict, Field

SEARCH_DIR = Path(__file__).parent
QUERIES = SEARCH_DIR / "queries.jsonl"
POOL = SEARCH_DIR / "pool.jsonl"
RUBRIC = SEARCH_DIR / "rubric.md"
JUDGMENTS = SEARCH_DIR / "judgments.jsonl"
HUMAN_SAMPLE = SEARCH_DIR / "human_sample.jsonl"
HUMAN_LABELS = SEARCH_DIR / "human_labels.jsonl"
# Reports for docs/results.md; ignored by git.
REPORTS_DIR = Path("data/evals/search")

TOP_FEATURES = 5
FEATURE_LENGTH = 200

type QueryType = Literal["head", "long_tail", "misspelled", "attribute", "natural_language"]
type Mode = Literal["keyword", "semantic", "hybrid", "reranked"]
type Grade = Literal[0, 1, 2, 3]


class Record(BaseModel):
    """One line of a file."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Query(Record):
    id: Annotated[str, Field(pattern=r"^[a-z]+(-[a-z]+)*-\d{2}$")]
    type: QueryType
    query: Annotated[str, Field(min_length=2, max_length=200)]
    note: Annotated[str, Field(min_length=10, max_length=200)]


class PoolMeta(Record):
    """First line of the pool: where it comes from."""

    search_api_commit: str
    # True when search-api had changes that are not in the commit.
    search_api_modified: bool
    modes: list[Mode]
    limit: int
    catalog_products: int
    queries: int
    pairs: int
    # Searches that ran into the time limit in every attempt, as "query id/mode".
    degraded: list[str]


class PoolPair(Record):
    query_id: str
    product_id: str
    modes: list[Mode]


class SampleMeta(Record):
    """First line of the sample for the human."""

    seed: int
    queries: int
    pairs_per_query: int


class SamplePair(Record):
    query_id: str
    product_id: str


class Judgment(Record):
    """Grade of the LLM judge, with everything that produced it."""

    query_id: str
    product_id: str
    grade: Grade
    reason: str
    model: str
    prompt_version: str
    temperature: float | None
    # Hash of the whole request; the same request is never paid for twice.
    request_sha: str
    input_tokens: int
    output_tokens: int


class HumanLabel(Record):
    query_id: str
    product_id: str
    grade: Grade
    labeled_at: str
    # The labels of the first round were saved without it, and their lines stay as they are.
    round: int = 1


class Product(BaseModel):
    """What the judge and the human see of a product."""

    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    brand: str | None
    category: str | None
    price: Decimal
    average_rating: Decimal
    rating_count: int
    features: list[str]
    image_url: str | None


PRODUCTS_SQL = """
SELECT p.id, p.title, b.name AS brand, c.path AS category, p.price, p.average_rating,
       p.rating_count, p.features::text AS features,
       (SELECT url FROM product_images i WHERE i.product_id = p.id ORDER BY position LIMIT 1)
           AS image_url
FROM products p
LEFT JOIN brands b ON b.id = p.brand_id
LEFT JOIN categories c ON c.id = p.category_id
WHERE p.id = ANY($1::text[])
"""


def read_lines[T: BaseModel](path: Path, record: type[T]) -> list[T]:
    """Read a file without a first line of its own type; a missing file is empty."""
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [record.model_validate_json(line) for line in lines if line]


def read_with_meta[M: BaseModel, T: BaseModel](
    path: Path, meta: type[M], record: type[T]
) -> tuple[M, list[T]]:
    """Read a file whose first line describes the others."""
    first, *lines = path.read_text(encoding="utf-8").splitlines()
    return meta.model_validate_json(first), [record.model_validate_json(line) for line in lines]


def write_lines(path: Path, records: Iterable[BaseModel]) -> None:
    """Replace a file at once, so a stopped run never leaves half of it."""
    temporary = path.with_suffix(".tmp")
    text = "".join(f"{record.model_dump_json()}\n" for record in records)
    temporary.write_text(text, encoding="utf-8", newline="\n")
    temporary.replace(path)


def drop_last_line(path: Path) -> None:
    """Remove the last line and leave the bytes of the others as they are."""
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:-1]))
    temporary.replace(path)


def append_line(path: Path, record: BaseModel) -> None:
    """Add a line and wait until it is on the disk."""
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write(f"{record.model_dump_json()}\n")
        file.flush()
        os.fsync(file.fileno())


def shorten(text: str) -> str:
    """Return the text on one line, cut at FEATURE_LENGTH characters."""
    line = " ".join(text.split())
    return line if len(line) <= FEATURE_LENGTH else f"{line[: FEATURE_LENGTH - 1]}…"


async def load_products(connection: asyncpg.Connection, ids: Sequence[str]) -> dict[str, Product]:
    """Load products by id. Raise ValueError when the catalog does not have all of them."""
    rows = await connection.fetch(PRODUCTS_SQL, sorted(set(ids)))
    products = {}
    for row in rows:
        features = [shorten(text) for text in json.loads(row["features"])[:TOP_FEATURES]]
        products[row["id"]] = Product.model_validate(dict(row) | {"features": features})
    missing = set(ids) - products.keys()
    if missing:
        raise ValueError(
            f"{len(missing)} products are not in the catalog, such as {min(missing)}; "
            "load the full catalog or run make eval-pool again"
        )
    return products
