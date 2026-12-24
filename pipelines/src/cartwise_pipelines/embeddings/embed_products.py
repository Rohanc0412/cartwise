"""Embed every product whose text or model changed since its embedding was made.

Each chunk is committed on its own, so a stopped run is finished by the next one. The hash is
compared for every product, so a change is found whoever made it.
"""

import asyncio
import json
import logging
import sys
import time
from collections.abc import Callable, Sequence
from itertools import batched
from pathlib import Path
from typing import Protocol

import asyncpg
import numpy as np
from cartwise_shared.embeddings import EMBEDDING, EmbeddingConfig
from numpy.typing import NDArray
from pgvector.asyncpg import register_vector
from pydantic import BaseModel
from tqdm import tqdm

from cartwise_pipelines.db import connect
from cartwise_pipelines.embeddings.text import EMBEDDING_INPUTS, document_text, embedding_hash
from cartwise_pipelines.logs import configure_logging
from cartwise_pipelines.settings import EmbeddingSettings

logger = logging.getLogger("embeddings.index")

type Vectors = NDArray[np.float32]

# About 7 to 25 seconds of work on a laptop, which is the most that stopping a run loses.
CHUNK_SIZE = 1024


class Encoder(Protocol):
    def encode(self, texts: Sequence[str]) -> Vectors:
        """Return one row per text, in the same order."""


class LazyEncoder:
    """Loads the encoder at the first text, so a run with nothing to embed takes only seconds."""

    def __init__(self, load: Callable[[], Encoder]) -> None:
        self._load = load
        self._encoder: Encoder | None = None

    def encode(self, texts: Sequence[str]) -> Vectors:
        if self._encoder is None:
            self._encoder = self._load()
        return self._encoder.encode(texts)


class IndexRun(BaseModel):
    """What one run did; saved for docs/results.md."""

    model: str
    revision: str
    products: int
    embedded: int
    seconds: float
    encode_seconds: float
    write_seconds: float
    products_per_second: float


async def embed_products(
    connection: asyncpg.Connection,
    encoder: Encoder,
    *,
    config: EmbeddingConfig = EMBEDDING,
    chunk_size: int = CHUNK_SIZE,
) -> IndexRun:
    start = time.perf_counter()
    encode_seconds = write_seconds = 0.0
    await register_vector(connection)
    products, pending = await _find_pending(connection, config)
    await connection.execute(
        "CREATE TEMP TABLE IF NOT EXISTS new_embeddings"
        " (id text PRIMARY KEY, embedding vector, embedding_hash text) ON COMMIT DELETE ROWS"
    )
    with tqdm(total=len(pending), unit="product", disable=not pending) as progress:
        for ids in batched(pending, chunk_size):
            # Read again, so that the hash belongs to the text that is embedded now.
            rows = await connection.fetch(f"{EMBEDDING_INPUTS} WHERE p.id = ANY($1)", ids)
            texts = [_text(row, config) for row in rows]
            began = time.perf_counter()
            vectors = await asyncio.to_thread(encoder.encode, texts)
            encoded = time.perf_counter()
            await _write(connection, rows, texts, vectors, config)
            encode_seconds += encoded - began
            write_seconds += time.perf_counter() - encoded
            progress.update(len(ids))
    if pending:
        await connection.execute("ANALYZE products")
    seconds = time.perf_counter() - start
    return IndexRun(
        model=config.model,
        revision=config.revision,
        products=products,
        embedded=len(pending),
        seconds=round(seconds, 1),
        encode_seconds=round(encode_seconds, 1),
        write_seconds=round(write_seconds, 1),
        products_per_second=round(len(pending) / seconds, 1),
    )


def _text(row: asyncpg.Record, config: EmbeddingConfig) -> str:
    return document_text(row["title"], row["brand"], json.loads(row["features"]), config)


async def _find_pending(
    connection: asyncpg.Connection, config: EmbeddingConfig
) -> tuple[int, list[str]]:
    """Return the number of products, and the ids of those without a current embedding."""
    products = 0
    pending = []
    async with connection.transaction():
        async for row in connection.cursor(f"{EMBEDDING_INPUTS} ORDER BY p.id", prefetch=5000):
            products += 1
            if row["embedding_hash"] != embedding_hash(_text(row, config), config):
                pending.append(row["id"])
    return products, pending


async def _write(
    connection: asyncpg.Connection,
    rows: Sequence[asyncpg.Record],
    texts: Sequence[str],
    vectors: Vectors,
    config: EmbeddingConfig,
) -> None:
    records = [
        (row["id"], vector, embedding_hash(text, config))
        for row, text, vector in zip(rows, texts, vectors, strict=True)
    ]
    async with connection.transaction():
        await connection.copy_records_to_table("new_embeddings", records=records)
        await connection.execute(
            "UPDATE products p SET embedding = n.embedding, embedding_hash = n.embedding_hash"
            " FROM new_embeddings n WHERE p.id = n.id"
        )


async def _run(settings: EmbeddingSettings) -> IndexRun:
    def load() -> Encoder:
        # Importing PyTorch is slow too.
        from cartwise_pipelines.embeddings.encoder import SentenceEncoder

        return SentenceEncoder(EMBEDDING, settings.models_dir)

    async with connect() as connection:
        return await embed_products(connection, LazyEncoder(load))


def save_report(report: BaseModel, file: Path) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    configure_logging()
    settings = EmbeddingSettings()
    try:
        run = asyncio.run(_run(settings))
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError) as error:
        logger.error(f"{error}; run make migrate first")
        return 1
    except (OSError, ValueError, asyncpg.PostgresError) as error:
        logger.error(str(error) or repr(error))
        return 1
    if run.embedded:
        save_report(run, settings.embeddings_dir / "index.json")
    logger.info("products embedded", extra=run.model_dump())
    return 0


if __name__ == "__main__":
    sys.exit(main())
