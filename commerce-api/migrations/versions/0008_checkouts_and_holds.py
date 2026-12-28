"""Checkouts and the stock that they hold; see docs/decisions/0001.

Revision: 0008
Follows: 0007
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "checkouts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_hash", sa.Text(), nullable=False),
        sa.Column("previous_session_hash", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('created', 'confirmed', 'expired', 'released')",
            name=op.f("ck_checkouts_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_checkouts")),
    )
    op.create_index(op.f("ix_checkouts_status_expires_at"), "checkouts", ["status", "expires_at"])
    op.create_index(op.f("ix_checkouts_session_hash"), "checkouts", ["session_hash"])
    op.create_index(
        op.f("ix_checkouts_previous_session_hash"), "checkouts", ["previous_session_hash"]
    )
    op.create_index(
        "uq_checkouts_active_session",
        "checkouts",
        ["session_hash"],
        unique=True,
        postgresql_where=sa.text("status = 'created'"),
    )
    op.create_table(
        "holds",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("checkout_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(10, 2), nullable=False),
        # The highest MAX_UNITS_PER_PRODUCT: a higher one needs a migration that replaces this.
        sa.CheckConstraint("quantity BETWEEN 1 AND 5", name=op.f("ck_holds_quantity_range")),
        sa.CheckConstraint("unit_price >= 0", name=op.f("ck_holds_unit_price_not_negative")),
        sa.ForeignKeyConstraint(
            ["checkout_id"], ["checkouts.id"], name=op.f("fk_holds_checkout_id")
        ),
        # A load of another catalog deletes products together with their inventory.
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_holds_product_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_holds")),
        sa.UniqueConstraint(
            "checkout_id", "product_id", name=op.f("uq_holds_checkout_id_product_id")
        ),
    )
    op.create_index(op.f("ix_holds_product_id"), "holds", ["product_id"])


def downgrade() -> None:
    op.drop_table("holds")
    op.drop_table("checkouts")
