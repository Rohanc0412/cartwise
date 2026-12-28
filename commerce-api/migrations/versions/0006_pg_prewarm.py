"""The extension with which search-api reads the products and their indexes into memory.

Revision: 0006
Follows: 0005
"""

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_prewarm")


def downgrade() -> None:
    # The extension stays: it may have been there before.
    pass
