"""Load the clean files into Postgres, or with --sample the small catalog that is in git.

Everything happens in one transaction. Afterwards the tables hold exactly the rows of the files,
so a second run changes nothing. Products that already exist keep their stock and their embedding;
when the text behind an embedding changed, its hash is cleared, so that make index replaces it.

One exception: a product with orders is never deleted. It keeps its stock and is marked as
discontinued, which hides it from shoppers, until a later load brings it back.
"""

import argparse
import asyncio
import logging
import random
import sys
from collections.abc import Iterable, Iterator, Sequence
from io import BytesIO
from itertools import batched
from pathlib import Path

import asyncpg
from zstandard import ZstdError

from cartwise_pipelines.db import connect
from cartwise_pipelines.embeddings.text import EMBEDDING_INPUTS
from cartwise_pipelines.ingest.files import CategoryFiles
from cartwise_pipelines.ingest.tables import (
    TABLES,
    Manifest,
    Table,
    decode_row,
    encode_row,
    read_lines,
    table_file,
)
from cartwise_pipelines.logs import configure_logging
from cartwise_pipelines.settings import Settings

logger = logging.getLogger("ingest.load")

BATCH_ROWS = 100_000
STOCK_SEED = 20261223
MAX_STOCK = 200
SOLD_OUT_SHARE = 0.05
INITIAL_LOAD = "initial load"
# Not in TABLES: their rows come and go with those of the products.
CHANGED_TOO = ("stock_adjustments", "holds")

# Two loads at the same time would block each other halfway. Ends with the transaction.
LOCK_CATALOG = "SELECT pg_advisory_xact_lock(hashtext('cartwise.ingest.load'))"

REMEMBER_EMBEDDED = f"""
CREATE TEMP TABLE embedded ON COMMIT DROP AS
SELECT id, title, brand, features FROM ({EMBEDDING_INPUTS}) i WHERE embedding_hash IS NOT NULL
"""  # noqa: S608

# Compares the text itself, because a source with more brands gives other ids to the same brands.
CLEAR_CHANGED = f"""
UPDATE products p SET embedding_hash = NULL
FROM embedded old JOIN ({EMBEDDING_INPUTS}) new USING (id)
WHERE p.id = old.id
    AND (old.title, old.brand, old.features) IS DISTINCT FROM (new.title, new.brand, new.features)
"""  # noqa: S608

# Orders start with a change of checkouts. So this waits for the orders in progress, and the rest of
# the load sees them; new ones wait, or are answered with 503, until the load ends.
LOCK_ORDERS = "LOCK TABLE checkouts IN SHARE MODE"
# Without its brand and category, because the load can delete them or give their ids to others.
DISCONTINUE = """
UPDATE products p SET discontinued_at = now(), brand_id = NULL, category_id = NULL
WHERE discontinued_at IS NULL
    AND NOT EXISTS (SELECT FROM staging_products s WHERE s.id = p.id)
    AND EXISTS (SELECT FROM order_items o WHERE o.product_id = p.id)
"""
BRING_BACK = """
UPDATE products p SET discontinued_at = NULL
FROM staging_products s WHERE s.id = p.id AND p.discontinued_at IS NOT NULL
"""


def starting_stock(product_id: str) -> int:
    """Return 0 for about 5% of the products, and 1 to 200 for the others.

    The number depends only on the seed and the id, so it is the same in the sample.
    """
    rng = random.Random(f"{STOCK_SEED}:{product_id}")  # noqa: S311
    return 0 if rng.random() < SOLD_OUT_SHARE else rng.randint(1, MAX_STOCK)


async def load_catalog(
    connection: asyncpg.Connection,
    folder: Path,
    *,
    batch_rows: int = BATCH_ROWS,
    keep_bigger: bool = False,
) -> dict[str, int]:
    """Make the tables equal to the files, except for products with orders.

    Return the number of rows per table.

    With keep_bigger, fail when the database holds more products than the files.
    """
    manifest = Manifest.load(folder)
    if manifest is None:
        raise FileNotFoundError(f"{folder} has no complete clean files")
    async with connection.transaction():
        await connection.execute(LOCK_CATALOG)
        products = await connection.fetchval(
            "SELECT count(*) FROM products WHERE discontinued_at IS NULL"
        )
        if keep_bigger and products > manifest.rows["products"]:
            raise ValueError(
                f"nothing loaded: the database holds {products:,} products and the sample only"
                f" {manifest.rows['products']:,}. To replace them, run make ingest-sample FORCE=1"
            )
        await connection.execute(REMEMBER_EMBEDDED)
        for table in TABLES:
            file = table_file(folder, table.name)
            lines = read_lines(file) if table.file else _stock_lines(folder)
            rows = await _stage(connection, table, lines, batch_rows)
            if table.file and rows != manifest.rows[table.name]:
                raise ValueError(f"{file} has {rows} rows, not {manifest.rows[table.name]}")
            if table.name == "products":
                await connection.execute(BRING_BACK)  # First: a discontinued one has no category.
            await connection.execute(_upsert(table))
            logger.info("loaded", extra={"table": table.name})
        await connection.execute(LOCK_ORDERS)
        await connection.execute(DISCONTINUE)
        for table in reversed(TABLES):
            await connection.execute(_delete_missing(table))
        await connection.execute(CLEAR_CHANGED)
    # Old statistics can make Postgres sort all products instead of using the vector index.
    for name in (*(table.name for table in TABLES), *CHANGED_TOO):
        await connection.execute(f"ANALYZE {name}")
    counts = {}
    for table in TABLES:
        counts[table.name] = await connection.fetchval(f"SELECT count(*) FROM {table.name}")  # noqa: S608
    if not counts["bought_together"]:
        logger.info("the source has no links for these products; bought_together stays empty")
    return counts


async def _stage(
    connection: asyncpg.Connection, table: Table, lines: Iterable[bytes], batch_rows: int
) -> int:
    """Copy the lines to a temporary table in batches, so that memory use stays small.

    Return the number of rows.
    """
    rows = 0
    staging = f"staging_{table.name}"
    await connection.execute(f"CREATE TEMP TABLE {staging} (LIKE {table.name}) ON COMMIT DROP")
    for batch in batched(lines, batch_rows):
        rows += len(batch)
        source = BytesIO(b"".join(batch))
        await connection.copy_to_table(staging, source=source, columns=table.columns, format="text")
    await connection.execute(f"ANALYZE {staging}")
    return rows


def _upsert(table: Table) -> str:
    columns = ", ".join(table.columns)
    key = ", ".join(table.columns[: table.key])
    values = table.columns[table.key :]
    action = "DO NOTHING"
    # Existing stock changes only through the inventory module of commerce-api.
    if values and table.name != "inventory":
        old = ", ".join(f"{table.name}.{column}" for column in values)
        new = ", ".join(f"excluded.{column}" for column in values)
        action = (
            f"DO UPDATE SET ({', '.join(values)}) = ROW({new})"
            f" WHERE ({old}) IS DISTINCT FROM ({new})"
        )
    insert = (
        f"INSERT INTO {table.name} ({columns}) SELECT {columns} FROM staging_{table.name}"  # noqa: S608
        f" ON CONFLICT ({key}) {action}"
    )
    if table.name != "inventory":
        return insert
    # The ledger that make invariants checks gets the stock of the new products only.
    return (
        f"WITH added AS ({insert} RETURNING product_id, available)"  # noqa: S608
        " INSERT INTO stock_adjustments (product_id, delta, reason)"
        f" SELECT product_id, available, '{INITIAL_LOAD}' FROM added"
    )


def _delete_missing(table: Table) -> str:
    same = " AND ".join(f"s.{column} = t.{column}" for column in table.columns[: table.key])
    statement = (
        f"DELETE FROM {table.name} t"  # noqa: S608
        f" WHERE NOT EXISTS (SELECT FROM staging_{table.name} s WHERE {same})"
    )
    if table.name in ("products", "inventory"):  # See DISCONTINUE.
        statement += (
            f" AND NOT EXISTS (SELECT FROM order_items o WHERE o.product_id = t.{table.columns[0]})"
        )
    return statement


def _stock_lines(folder: Path) -> Iterator[bytes]:
    for line in read_lines(table_file(folder, "products")):
        product_id = decode_row(line)[0] or ""
        yield encode_row((product_id, str(starting_stock(product_id)), "0", "1"))


async def _load(folder: Path, *, keep_bigger: bool) -> dict[str, int]:
    async with connect() as connection:
        return await load_catalog(connection, folder, keep_bigger=keep_bigger)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("category", nargs="?", help="default: INGEST_CATEGORY")
    parser.add_argument("--sample", action="store_true", help="load the sample that is in git")
    parser.add_argument(
        "--force", action="store_true", help="let the sample replace a bigger catalog"
    )
    args = parser.parse_args(argv)
    configure_logging()
    settings = Settings()
    try:
        category = args.category or settings.ingest_category
        folder = settings.ingest_sample_dir
        if not args.sample:
            folder = settings.ingest_clean_dir / CategoryFiles(Path(), category).folder.name
        logger.info("loading", extra={"folder": str(folder), "stock_seed": STOCK_SEED})
        counts = asyncio.run(_load(folder, keep_bigger=args.sample and not args.force))
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError) as error:
        logger.error(f"{error}; run make migrate first")
        return 1
    except (OSError, ValueError, ZstdError, asyncpg.PostgresError) as error:
        logger.error(str(error) or repr(error))
        return 1
    logger.info("catalog loaded", extra={"rows": counts})
    return 0


if __name__ == "__main__":
    sys.exit(main())
