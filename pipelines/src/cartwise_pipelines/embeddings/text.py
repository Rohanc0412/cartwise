"""The text that stands for a product, and the hash that tells when its embedding is out of date."""

import hashlib
import json
from collections.abc import Iterable

from cartwise_shared.embeddings import EMBEDDING, EmbeddingConfig

FEATURES = 5

# The parts of the text, in SQL. The loader compares them before and after a load.
EMBEDDING_INPUTS = f"""
SELECT p.id, p.title, b.name AS brand, p.embedding_hash,
    jsonb_path_query_array(p.features, '$[0 to {FEATURES - 1}]') AS features
FROM products p LEFT JOIN brands b ON b.id = p.brand_id
"""  # noqa: S608


def document_text(
    title: str, brand: str | None, features: Iterable[str], config: EmbeddingConfig = EMBEDDING
) -> str:
    """Join the parts with the most important first, because the model cuts off a long text."""
    parts = [title, brand or "", *list(features)[:FEATURES]]
    return config.document_prefix + "\n".join(part for part in parts if part)


def embedding_hash(text: str, config: EmbeddingConfig = EMBEDDING) -> str:
    """Hash everything that decides the vector: the text, the model and how it is used."""
    parts = [config.model, config.revision, config.max_input_tokens, config.normalized, text]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()
