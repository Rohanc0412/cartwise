"""Write the interactions of the shoppers, from the reviews in Postgres, to a file.

The reviews of a shopper in the order of time stand for the purchase history. The file has all
shoppers and products: dropping rare ones here would count interactions from after the cutoffs of
split.py, so that one filters each history. The same reviews always give the same file.
"""

import argparse
import asyncio
import io
import logging
import sys
from pathlib import Path

import asyncpg
import polars as pl

from cartwise_pipelines.db import connect
from cartwise_pipelines.logs import configure_logging

logger = logging.getLogger("recommendations.build_interactions")

INTERACTIONS = Path("data/recs/interactions.parquet")

PAIR = ("shopper_id", "product_id")
# Orders the history of each shopper. The product ID decides between interactions of the same time.
HISTORY_ORDER = ("shopper_id", "timestamp", "product_id")
SCHEMA = pl.Schema(
    {
        "shopper_id": pl.String(),
        "product_id": pl.String(),
        "timestamp": pl.Datetime("us", "UTC"),
        "rating": pl.Int8(),
    }
)

# The time in microseconds, because it is exact and faster to read than text.
REVIEWS = """
SELECT shopper_id, product_id, (extract(epoch FROM timestamp) * 1000000)::bigint, rating
FROM reviews
"""


def first_per_product(reviews: pl.DataFrame) -> pl.DataFrame:
    """Keep the earliest review of each shopper and product, in the order of the histories.

    This drops exact duplicates, and also later reviews of the same product. Those would put the
    same shopper and product into train and test.
    """
    ordered = reviews.sort(*HISTORY_ORDER, "rating")
    return ordered.unique(PAIR, keep="first", maintain_order=True)


async def build_interactions(connection: asyncpg.Connection, file: Path) -> None:
    # COPY, because fetching millions of rows as Python objects is slow and needs much memory.
    csv = io.BytesIO()
    await connection.copy_from_query(REVIEWS, output=csv, format="csv")
    csv.seek(0)
    columns = pl.Schema({**SCHEMA, "timestamp": pl.Int64()})
    reviews = pl.read_csv(csv, has_header=False, schema=columns).cast(SCHEMA)
    interactions = first_per_product(reviews)
    file.parent.mkdir(parents=True, exist_ok=True)
    interactions.write_parquet(file, metadata={"source_reviews": str(reviews.height)})
    logger.info(
        "interactions written",
        extra={
            "file": str(file),
            "source_reviews": reviews.height,
            "exact_duplicates": reviews.height - reviews.unique().height,
            "interactions": interactions.height,
        },
    )


async def _run() -> None:
    async with connect() as connection:
        await build_interactions(connection, INTERACTIONS)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    configure_logging()
    try:
        asyncio.run(_run())
    except (OSError, ValueError, asyncpg.PostgresError) as error:
        logger.error(str(error) or repr(error))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
