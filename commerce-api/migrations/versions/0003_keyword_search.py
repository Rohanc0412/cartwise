"""Full-text search over products, and trigram indexes for autocomplete.

Triggers keep products.search_vector current. A generated column cannot do it, because the name of
the brand is in another table. The triggers work for every writer, so the loader of the pipelines
does not know about the column.

Revision: 0003
Follows: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None

# For jsonb, to_tsvector reads each string of the array and leaves a gap between two of them, so a
# phrase does not match across features.
VECTOR_FUNCTION = """
CREATE FUNCTION product_search_vector(title text, brand text, features jsonb, description text)
RETURNS tsvector LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT setweight(to_tsvector('english', title), 'A')
        || setweight(to_tsvector('english', coalesce(brand, '')), 'B')
        || setweight(to_tsvector('english', features), 'C')
        || setweight(to_tsvector('english', description), 'D')
$$
"""

PRODUCTS_FUNCTION = """
CREATE FUNCTION products_set_search_vector() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.search_vector := product_search_vector(
        NEW.title,
        (SELECT name FROM brands WHERE id = NEW.brand_id),
        NEW.features,
        NEW.description
    );
    RETURN NEW;
END
$$
"""

PRODUCTS_TRIGGER = """
CREATE TRIGGER products_search_vector
BEFORE INSERT OR UPDATE OF title, brand_id, features, description ON products
FOR EACH ROW EXECUTE FUNCTION products_set_search_vector()
"""

# Once per statement, because a load can rename thousands of brands at the same time. This update
# does not fire the trigger on products, which only watches the columns that the text comes from.
BRANDS_FUNCTION = """
CREATE FUNCTION brands_update_search_vector() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE products p
    SET search_vector = product_search_vector(p.title, n.name, p.features, p.description)
    FROM new_brands n JOIN old_brands o ON o.id = n.id
    WHERE p.brand_id = n.id AND n.name <> o.name;
    RETURN NULL;
END
$$
"""

BRANDS_TRIGGER = """
CREATE TRIGGER brands_search_vector
AFTER UPDATE ON brands
REFERENCING OLD TABLE AS old_brands NEW TABLE AS new_brands
FOR EACH STATEMENT EXECUTE FUNCTION brands_update_search_vector()
"""

BACKFILL = """
UPDATE products p
SET search_vector = product_search_vector(
    p.title, (SELECT name FROM brands WHERE id = p.brand_id), p.features, p.description
)
"""


def upgrade() -> None:
    # infra/postgres/init also creates it, but other databases do not run that file.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.add_column("products", sa.Column("search_vector", postgresql.TSVECTOR(), nullable=True))
    op.execute(VECTOR_FUNCTION)
    op.execute(BACKFILL)
    op.execute(PRODUCTS_FUNCTION)
    op.execute(PRODUCTS_TRIGGER)
    op.execute(BRANDS_FUNCTION)
    op.execute(BRANDS_TRIGGER)
    # After the backfill, because building a GIN index once is faster than updating it per row.
    op.create_index(
        "ix_products_search_vector", "products", ["search_vector"], postgresql_using="gin"
    )
    op.create_index(
        "ix_products_title_trgm",
        "products",
        ["title"],
        postgresql_using="gin",
        postgresql_ops={"title": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_brands_name_trgm",
        "brands",
        ["name"],
        postgresql_using="gin",
        postgresql_ops={"name": "gin_trgm_ops"},
    )
    # The planner needs to know how often each word occurs.
    op.execute("ANALYZE products")


def downgrade() -> None:
    # pg_trgm stays: it may have been there before.
    op.drop_index("ix_brands_name_trgm", table_name="brands")
    op.drop_index("ix_products_title_trgm", table_name="products")
    op.drop_index("ix_products_search_vector", table_name="products")
    op.execute("DROP TRIGGER brands_search_vector ON brands")
    op.execute("DROP FUNCTION brands_update_search_vector()")
    op.execute("DROP TRIGGER products_search_vector ON products")
    op.execute("DROP FUNCTION products_set_search_vector()")
    op.execute("DROP FUNCTION product_search_vector(text, text, jsonb, text)")
    op.drop_column("products", "search_vector")
