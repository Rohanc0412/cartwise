"""The sentence-transformers model of the shared configuration, on the CPU."""

import os
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import SimpleQueue

import numpy as np
import torch
from cartwise_shared.embeddings import EmbeddingConfig
from numpy.typing import NDArray
from sentence_transformers import SentenceTransformer

type Vectors = NDArray[np.float32]

# Measured on an i9-14900HX with 32 logical cores: 8 workers with 4 threads each embed about 90
# products per second, one worker with all cores 65. Batches of 8 beat 16, 32 and 64.
THREADS_PER_WORKER = 4
BATCH_SIZE = 8


class SentenceEncoder:
    """Encodes batches in parallel. Each worker has its own model, because tokenizers keep state."""

    def __init__(
        self, config: EmbeddingConfig, models_dir: Path, workers: int | None = None
    ) -> None:
        workers = workers or max(1, (os.cpu_count() or 1) // THREADS_PER_WORKER)
        self._dimension = config.dimension
        self._normalize = config.normalized
        self._models: SimpleQueue[SentenceTransformer] = SimpleQueue()
        for _ in range(workers):
            model = _load(config, models_dir)
            model.max_seq_length = config.max_input_tokens
            self._models.put(model)
        torch.set_num_threads(THREADS_PER_WORKER)
        # The setting counts per thread, so each worker needs it too.
        self._pool = ThreadPoolExecutor(
            workers, initializer=torch.set_num_threads, initargs=(THREADS_PER_WORKER,)
        )

    def encode(self, texts: Sequence[str]) -> Vectors:
        """Return one row per text, in the same order."""
        # Texts of similar length share a batch, because all are padded to the longest. The longest
        # go first, so that no worker starts a slow batch at the end.
        order = sorted(range(len(texts)), key=lambda index: len(texts[index]), reverse=True)
        batches = [order[start : start + BATCH_SIZE] for start in range(0, len(order), BATCH_SIZE)]
        parts = self._pool.map(lambda batch: self._encode([texts[i] for i in batch]), batches)
        vectors = np.empty((len(texts), self._dimension), dtype=np.float32)
        for batch, part in zip(batches, parts, strict=True):
            vectors[batch] = part
        return vectors

    def _encode(self, texts: list[str]) -> Vectors:
        model = self._models.get()
        try:
            return model.encode(
                texts,
                batch_size=BATCH_SIZE,
                normalize_embeddings=self._normalize,
                show_progress_bar=False,
            )
        finally:
            self._models.put(model)


def _load(config: EmbeddingConfig, models_dir: Path) -> SentenceTransformer:
    """Load the model from models_dir, and download it only when it is not complete there."""

    def load(*, offline: bool) -> SentenceTransformer:
        return SentenceTransformer(
            config.model,
            revision=config.revision,
            cache_folder=str(models_dir),
            device="cpu",
            local_files_only=offline,
        )

    try:
        return load(offline=True)
    except OSError:
        return load(offline=False)
