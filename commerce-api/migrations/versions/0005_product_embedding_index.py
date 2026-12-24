"""HNSW index for the nearest products by cosine distance.

It is built concurrently, so products can be read and changed during the build. That needs a
migration of its own: it cannot run in a transaction, so after a failure only this part is repeated.

m = 16 (links per product) and ef_construction = 64 (candidates per insert) are the defaults of
pgvector. docs/results.md has the recall that they give on this catalog; larger values make the
index larger and every insert slower.

Revision: 0005
Follows: 0004
"""

import logging
import time

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

logger = logging.getLogger("alembic.0005")

INDEX = "ix_products_embedding"


def upgrade() -> None:
    with op.get_context().autocommit_block():
        # A concurrent build that failed leaves an unusable index behind.
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {INDEX}")
        # The build is much faster while the graph fits in this memory; 105,000 products need about
        # 250 MB. Parallel workers would need it as shared memory, of which Docker gives only 64 MB.
        op.execute("SET maintenance_work_mem = '512MB'")
        op.execute("SET max_parallel_maintenance_workers = 0")
        start = time.monotonic()
        op.create_index(
            INDEX,
            "products",
            ["embedding"],
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_concurrently=True,
        )
        logger.info("built %s in %.1f s", INDEX, time.monotonic() - start)
        op.execute("RESET max_parallel_maintenance_workers")
        op.execute("RESET maintenance_work_mem")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name="products", postgresql_concurrently=True)
