"""The query side and the stored vectors must agree."""

from cartwise_shared.embeddings import EMBEDDING
from commerce_api.models import Product
from pgvector.sqlalchemy import VECTOR


def test_the_column_has_the_dimension_of_the_model() -> None:
    column = Product.__table__.c.embedding.type

    assert isinstance(column, VECTOR)
    assert column.dim == EMBEDDING.dimension


def test_the_revision_is_a_commit() -> None:
    # A branch such as "main" could change the model without changing any hash.
    assert len(EMBEDDING.revision) == 40
    assert int(EMBEDDING.revision, 16)
