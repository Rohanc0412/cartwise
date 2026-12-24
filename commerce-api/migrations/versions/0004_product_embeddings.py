"""Columns for the embedding of each product; make index fills them.

embedding_hash is the hash of the text and the model behind the vector. NULL means that the vector
is missing or no longer fits the text.

Revision: 0004
Follows: 0003
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # infra/postgres/init also creates it, but other databases do not run that file.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    # 384 is the dimension in cartwise_shared.embeddings. Without a default, adding the columns
    # does not rewrite the table.
    op.add_column("products", sa.Column("embedding", VECTOR(384), nullable=True))
    op.add_column("products", sa.Column("embedding_hash", sa.Text(), nullable=True))


def downgrade() -> None:
    # The extension stays: it may have been there before.
    op.drop_column("products", "embedding_hash")
    op.drop_column("products", "embedding")
