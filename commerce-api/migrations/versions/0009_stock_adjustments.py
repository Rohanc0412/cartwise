"""The ledger of stock changes that are not reservations, which make invariants checks.

Revision: 0009
Follows: 0008
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None

# Units that are sold already have left the inventory, but they were part of the initial stock.
BACKFILL = """
INSERT INTO stock_adjustments (product_id, delta, reason)
SELECT i.product_id, i.available + i.reserved + coalesce(s.sold, 0), 'initial load'
FROM inventory i
LEFT JOIN (
    SELECT h.product_id, sum(h.quantity) AS sold
    FROM holds h JOIN checkouts c ON c.id = h.checkout_id
    WHERE c.status = 'confirmed'
    GROUP BY h.product_id
) s ON s.product_id = i.product_id
"""


def upgrade() -> None:
    op.create_table(
        "stock_adjustments",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("product_id", sa.Text(), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        # A load of another catalog deletes products together with their inventory.
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_stock_adjustments_product_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_adjustments")),
    )
    op.execute(BACKFILL)
    op.create_index(op.f("ix_stock_adjustments_product_id"), "stock_adjustments", ["product_id"])


def downgrade() -> None:
    op.drop_table("stock_adjustments")
