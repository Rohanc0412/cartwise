"""An index with all that the star counts of a product page need.

Without it, Postgres reads every review of the product from the table, most of them on a page of
their own. The reviews of the 100 most popular products are on 771 MB of pages, which pushed the
products and indexes that search-api needs out of the memory of Postgres.

Revision: 0012
Follows: 0011
"""

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # Not concurrently: only a load of the catalog writes reviews.
    op.create_index(op.f("ix_reviews_product_id_rating"), "reviews", ["product_id", "rating"])


def downgrade() -> None:
    op.drop_index(op.f("ix_reviews_product_id_rating"), table_name="reviews")
