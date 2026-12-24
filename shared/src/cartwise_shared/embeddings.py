"""The embedding model. Stored vectors and query vectors are only comparable if both sides use this.

After a change of the model, `make index` embeds every product again. Another dimension also needs
a migration in commerce-api.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class EmbeddingConfig:
    model: str
    revision: str  # A commit of the model repository, so the weights can never change.
    dimension: int
    max_input_tokens: int  # The model ignores the rest of a longer text.
    normalized: bool  # Vectors have length 1, so cosine similarity equals the inner product.
    query_prefix: str
    document_prefix: str


# bge expects an instruction before a short query, and none before a document.
EMBEDDING = EmbeddingConfig(
    model="BAAI/bge-small-en-v1.5",
    revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
    dimension=384,
    max_input_tokens=512,
    normalized=True,
    query_prefix="Represent this sentence for searching relevant passages: ",
    document_prefix="",
)
