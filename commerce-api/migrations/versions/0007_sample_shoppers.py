"""The shoppers that a visitor can sign in as; make sample-shoppers of the pipelines fills it.

Revision: 0007
Follows: 0006
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "sample_shoppers",
        sa.Column("position", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("shopper_id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("top_categories", postgresql.ARRAY(sa.Text()), nullable=False),
        # A load of another catalog deletes shoppers before the table is filled again.
        sa.ForeignKeyConstraint(
            ["shopper_id"],
            ["shoppers.id"],
            name=op.f("fk_sample_shoppers_shopper_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("position", name=op.f("pk_sample_shoppers")),
        sa.UniqueConstraint("shopper_id", name=op.f("uq_sample_shoppers_shopper_id")),
    )


def downgrade() -> None:
    op.drop_table("sample_shoppers")
