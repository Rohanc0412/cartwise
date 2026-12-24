"""Print the nearest neighbors of a few random products, for a human to judge."""

import argparse
import asyncio
import logging
import random
import sys

import asyncpg
from cartwise_shared.embeddings import EMBEDDING
from pydantic import BaseModel

from cartwise_pipelines.db import connect
from cartwise_pipelines.embeddings.embed_products import save_report
from cartwise_pipelines.logs import configure_logging
from cartwise_pipelines.settings import EmbeddingSettings

logger = logging.getLogger("embeddings.sanity")

PRODUCTS = 5
NEIGHBORS = 5
SEED = 20261224
INDEX = "ix_products_embedding"

NEAREST = """
SELECT id, title, 1 - (embedding <=> $1::text::vector) AS similarity
FROM products ORDER BY embedding <=> $1::text::vector LIMIT $2
"""


class Neighbor(BaseModel):
    id: str
    title: str
    similarity: float


class ProductNeighbors(BaseModel):
    id: str
    title: str
    neighbors: list[Neighbor]


class SanityReport(BaseModel):
    model: str
    revision: str
    seed: int
    catalog_products: int
    products: list[ProductNeighbors]


async def find_neighbors(
    connection: asyncpg.Connection,
    *,
    products: int = PRODUCTS,
    neighbors: int = NEIGHBORS,
    seed: int = SEED,
) -> SanityReport:
    """Choose random products and look up their neighbors with the HNSW index."""
    ids = [
        row["id"]
        for row in await connection.fetch(
            "SELECT id FROM products WHERE embedding IS NOT NULL ORDER BY id"
        )
    ]
    if not ids:
        raise ValueError("no product has an embedding; run make index first")
    chosen = random.Random(seed).sample(ids, min(products, len(ids)))  # noqa: S311
    found = []
    async with connection.transaction(readonly=True):
        # In a tiny catalog Postgres would rather read and sort all rows.
        await connection.execute("SET LOCAL enable_seqscan = off; SET LOCAL enable_sort = off")
        for product_id in chosen:
            [row] = await connection.fetch(
                "SELECT title, embedding::text AS embedding FROM products WHERE id = $1", product_id
            )
            # One more, because the nearest product is the product itself.
            args = (row["embedding"], neighbors + 1)
            plan = await connection.fetch(f"EXPLAIN {NEAREST}", *args)
            if not any(INDEX in line[0] for line in plan):
                raise ValueError(f"the query does not use {INDEX}; run make migrate")
            nearest = [
                Neighbor(**item)
                for item in await connection.fetch(NEAREST, *args)
                if item["id"] != product_id
            ]
            found.append(
                ProductNeighbors(id=product_id, title=row["title"], neighbors=nearest[:neighbors])
            )
    return SanityReport(
        model=EMBEDDING.model,
        revision=EMBEDDING.revision,
        seed=seed,
        catalog_products=len(ids),
        products=found,
    )


def format_report(report: SanityReport) -> str:
    """Return the report as text for the terminal."""
    lines = [f"Nearest neighbors with {report.model}, seed {report.seed}"]
    for product in report.products:
        lines += ["", f"{product.id}  {product.title}"]
        lines += [f"  {n.similarity:.3f}  {n.id}  {n.title}" for n in product.neighbors]
    return "\n".join(lines) + "\n"


async def _run() -> SanityReport:
    async with connect() as connection:
        return await find_neighbors(connection)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    configure_logging()
    try:
        report = asyncio.run(_run())
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError) as error:
        logger.error(f"{error}; run make migrate first")
        return 1
    except (OSError, ValueError, asyncpg.PostgresError) as error:
        logger.error(str(error) or repr(error))
        return 1
    # Titles may hold characters that a Windows console code page cannot show.
    encoding = sys.stdout.encoding or "utf-8"
    sys.stdout.write(format_report(report).encode(encoding, "replace").decode(encoding))
    save_report(report, EmbeddingSettings().embeddings_dir / "sanity.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
