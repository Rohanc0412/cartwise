"""Indexes in the order of each sort of the product list.

The columns and directions are those of the ORDER BY in commerce_api.catalog.queries, so Postgres
reads one page from the index instead of sorting all products.

Revision: 0002
Follows: 0001
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None

INDEXES = {
    "ix_products_popularity": ["rating_count DESC", "id DESC"],
    "ix_products_price": ["price", "id"],  # Read backward for the highest price first.
    "ix_products_rating": ["average_rating DESC", "rating_count DESC", "id DESC"],
    "ix_products_category_popularity": ["category_id", "rating_count DESC", "id DESC"],
}


def upgrade() -> None:
    for name, columns in INDEXES.items():
        op.create_index(name, "products", [sa.text(column) for column in columns])


def downgrade() -> None:
    for name in reversed(INDEXES):
        op.drop_index(name, table_name="products")
