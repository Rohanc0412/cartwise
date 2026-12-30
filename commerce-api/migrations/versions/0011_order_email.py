"""The email address of an order, and the photos of its items.

Revision: 0011
Follows: 0010
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # Nullable, because nobody asked for the address of the orders that exist already.
    op.add_column("orders", sa.Column("email", sa.Text(), nullable=True))
    # Nullable, because a product can have no photo. Items ordered before keep none: the photo of
    # today may not be the one that the shopper saw.
    op.add_column("order_items", sa.Column("image_url", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("order_items", "image_url")
    op.drop_column("orders", "email")
