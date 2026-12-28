"""Choose the shoppers that a visitor can sign in as, and store them in sample_shoppers.

The choice reads many reviews, so it is made once per catalog and not in a request. The same catalog
always gives the same shoppers.
"""

import argparse
import asyncio
import logging
import sys

import asyncpg

from cartwise_pipelines.db import connect
from cartwise_pipelines.ingest.load import LOCK_CATALOG
from cartwise_pipelines.logs import configure_logging

logger = logging.getLogger("sample_shoppers")

MIN_REVIEWS = 10
TOP_CATEGORIES = 3
# Shoppers to choose from. Ranking the categories of all takes seconds; these still differ enough.
CANDIDATES = 300
# Invented, one per sample shopper.
DISPLAY_NAMES = (
    "Maya Torres",
    "Owen Clarke",
    "Priya Nair",
    "Lucas Weber",
    "Hana Sato",
    "Samuel Okoye",
)

# Shoppers with different favorite categories, from the most common favorite down. The md5 of the ID
# is an order that looks random but stays the same.
CHOOSE = """
WITH active AS (
    SELECT shopper_id FROM reviews
    GROUP BY shopper_id HAVING count(*) >= $1
    ORDER BY md5(shopper_id) LIMIT $2
), counted AS (
    -- The second level of the path, because one top category holds nearly the whole catalog.
    SELECT r.shopper_id, coalesce(nullif(split_part(c.path, ' > ', 2), ''), c.path) AS category,
        count(*) AS reviews
    FROM active
    JOIN reviews r USING (shopper_id)
    JOIN products p ON p.id = r.product_id
    JOIN categories c ON c.id = p.category_id
    GROUP BY 1, 2
), ranked AS (
    SELECT shopper_id, category,
        row_number() OVER (PARTITION BY shopper_id ORDER BY reviews DESC, category) AS rank
    FROM counted
), favorites AS (
    SELECT shopper_id, array_agg(category ORDER BY rank) AS top_categories
    FROM ranked WHERE rank <= $3
    GROUP BY shopper_id
), numbered AS (
    SELECT shopper_id, top_categories,
        row_number() OVER (PARTITION BY top_categories[1] ORDER BY md5(shopper_id)) AS number,
        count(*) OVER (PARTITION BY top_categories[1]) AS shared_by
    FROM favorites
)
SELECT shopper_id, top_categories FROM numbered
ORDER BY number, shared_by DESC, md5(shopper_id)
LIMIT $4
"""


async def fill_sample_shoppers(connection: asyncpg.Connection) -> int:
    """Replace the rows of sample_shoppers and return how many there are now."""
    async with connection.transaction():
        await connection.execute(LOCK_CATALOG)
        chosen = await connection.fetch(
            CHOOSE, MIN_REVIEWS, CANDIDATES, TOP_CATEGORIES, len(DISPLAY_NAMES)
        )
        await connection.execute("DELETE FROM sample_shoppers")
        await connection.executemany(
            "INSERT INTO sample_shoppers (position, shopper_id, display_name, top_categories)"
            " VALUES ($1, $2, $3, $4)",
            [
                (position, row["shopper_id"], name, row["top_categories"])
                for position, (name, row) in enumerate(
                    zip(DISPLAY_NAMES, chosen, strict=False), start=1
                )
            ],
        )
    if len(chosen) < len(DISPLAY_NAMES):
        # Not an error: the catalog is still good for everything except signing in.
        logger.warning(
            "the catalog has too few shoppers with enough reviews; without any, nobody can sign in",
            extra={
                "found": len(chosen),
                "wanted": len(DISPLAY_NAMES),
                "min_reviews": MIN_REVIEWS,
            },
        )
    return len(chosen)


async def _run() -> int:
    async with connect() as connection:
        return await fill_sample_shoppers(connection)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    configure_logging()
    try:
        rows = asyncio.run(_run())
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError) as error:
        logger.error(f"{error}; run make migrate first")
        return 1
    except (OSError, ValueError, asyncpg.PostgresError) as error:
        logger.error(str(error) or repr(error))
        return 1
    logger.info("sample shoppers stored", extra={"rows": rows})
    return 0


if __name__ == "__main__":
    sys.exit(main())
