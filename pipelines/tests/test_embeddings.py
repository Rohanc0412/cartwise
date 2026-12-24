"""Embedding products on a real Postgres, with encoders that need no download."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import asyncpg
import numpy as np
import pytest
from cartwise_pipelines.embeddings.embed_products import LazyEncoder, Vectors, embed_products
from cartwise_pipelines.embeddings.encoder import SentenceEncoder
from cartwise_pipelines.embeddings.sanity import find_neighbors, format_report
from cartwise_pipelines.embeddings.text import document_text, embedding_hash
from cartwise_pipelines.ingest.clean import clean_category
from cartwise_pipelines.ingest.files import CategoryFiles
from cartwise_pipelines.ingest.load import load_catalog
from cartwise_pipelines.ingest.tables import (
    decode_row,
    encode_row,
    read_lines,
    table_file,
    write_lines,
)
from cartwise_shared.embeddings import EMBEDDING
from sentence_transformers import SentenceTransformer
from sentence_transformers.sentence_transformer.modules import Pooling, Transformer
from transformers import BertConfig, BertModel, BertTokenizer

PRODUCTS = 7  # In the fixture category.


class FakeEncoder:
    """Vectors that depend only on the text; `fail_after` calls it stops like a killed run."""

    def __init__(self, fail_after: int | None = None) -> None:
        self.texts: list[str] = []
        self.calls = 0
        self.fail_after = fail_after

    def encode(self, texts: Sequence[str]) -> Vectors:
        if self.calls == self.fail_after:
            raise KeyboardInterrupt
        self.calls += 1
        self.texts += texts
        seeds = [int.from_bytes(hashlib.sha256(text.encode()).digest()[:8]) for text in texts]
        rows = [np.random.default_rng(seed).normal(size=EMBEDDING.dimension) for seed in seeds]
        return np.array([row / np.linalg.norm(row) for row in rows], dtype=np.float32)


@pytest.fixture
def folder(raw_files: CategoryFiles, tmp_path: Path) -> Path:
    clean_category(raw_files, tmp_path / "clean", cap=100, min_reviews=2)
    return tmp_path / "clean"


@pytest.fixture
async def catalog(database: asyncpg.Connection, folder: Path) -> asyncpg.Connection:
    await load_catalog(database, folder)
    return database


async def stored(database: asyncpg.Connection) -> dict[str, tuple[str | None, str | None]]:
    rows = await database.fetch("SELECT id, embedding::text AS e, embedding_hash FROM products")
    return {row["id"]: (row["e"], row["embedding_hash"]) for row in rows}


# Text and hash


def test_text_has_title_brand_and_the_first_five_features() -> None:
    features = [f"feature {n}" for n in range(1, 8)]

    text = document_text("Pad", "Acme", features)

    assert text == "Pad\nAcme\nfeature 1\nfeature 2\nfeature 3\nfeature 4\nfeature 5"


def test_text_leaves_out_what_is_missing() -> None:
    assert document_text("Pad", None, []) == "Pad"
    assert document_text("Pad", None, ["", "Soft"]) == "Pad\nSoft"


def test_text_starts_with_the_document_prefix() -> None:
    config = replace(EMBEDDING, document_prefix="passage: ")

    assert document_text("Pad", "Acme", [], config) == "passage: Pad\nAcme"


def test_hash_depends_on_the_text_and_the_model() -> None:
    hashes = {
        embedding_hash("Pad"),
        embedding_hash("Pads"),
        embedding_hash("Pad", replace(EMBEDDING, model="other/model")),
        embedding_hash("Pad", replace(EMBEDDING, revision="0" * 40)),
    }

    assert len(hashes) == 4
    assert embedding_hash("Pad") == embedding_hash("Pad")


# The real encoder class, around a tiny model with random weights


@pytest.fixture(scope="module")
def tiny_model(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("model")
    words = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "soft", "pad", "grip"]
    (folder / "vocab.txt").write_text("\n".join(words), encoding="utf-8")
    BertTokenizer(str(folder / "vocab.txt")).save_pretrained(folder / "bert")
    config = BertConfig(
        vocab_size=len(words),
        hidden_size=EMBEDDING.dimension,
        num_hidden_layers=1,
        num_attention_heads=2,
        intermediate_size=8,
        max_position_embeddings=16,
    )
    BertModel(config).save_pretrained(folder / "bert")
    transformer = Transformer(str(folder / "bert"))
    pooling = Pooling(EMBEDDING.dimension, pooling_mode="cls")
    SentenceTransformer(modules=[transformer, pooling], device="cpu").save(str(folder / "st"))
    return folder / "st"


def test_encoder_truncates_normalizes_and_keeps_the_order(tiny_model: Path) -> None:
    config = replace(EMBEDDING, model=str(tiny_model), max_input_tokens=6)
    encoder = SentenceEncoder(config, tiny_model.parent, workers=2)
    # Six tokens are [CLS], four words and [SEP].
    texts = ["soft pad grip soft pad pad", "pad", "soft pad grip soft", "soft pad grip"] * 5

    vectors = encoder.encode(texts)

    assert vectors.shape == (20, EMBEDDING.dimension)
    assert np.linalg.norm(vectors, axis=1) == pytest.approx(1, abs=1e-5)
    assert vectors[0] == pytest.approx(vectors[2], abs=1e-5)
    assert np.abs(vectors[2] - vectors[3]).max() > 1e-3
    assert np.abs(vectors[1] - vectors[3]).max() > 1e-3
    assert vectors[:4] == pytest.approx(vectors[4:8], abs=1e-5)


# Runs


async def test_a_run_embeds_every_product(catalog: asyncpg.Connection) -> None:
    encoder = FakeEncoder()

    result = await embed_products(catalog, encoder, chunk_size=3)

    assert (result.products, result.embedded) == (PRODUCTS, PRODUCTS)
    assert encoder.calls == 3
    row = await catalog.fetchrow(
        "SELECT p.title, b.name, p.features, p.embedding::text AS e, p.embedding_hash"
        " FROM products p LEFT JOIN brands b ON b.id = p.brand_id WHERE p.id = 'D01'"
    )
    assert row is not None
    text = document_text(row["title"], row["name"], json.loads(row["features"]))
    assert text in encoder.texts
    assert row["embedding_hash"] == embedding_hash(text)
    expected = FakeEncoder().encode([text])[0]
    assert json.loads(row["e"]) == pytest.approx(expected, abs=1e-6)


async def test_a_second_run_embeds_nothing(catalog: asyncpg.Connection) -> None:
    await embed_products(catalog, FakeEncoder())
    before = await stored(catalog)
    encoder = FakeEncoder()

    result = await embed_products(catalog, encoder)

    assert (result.products, result.embedded, encoder.calls) == (PRODUCTS, 0, 0)
    assert await stored(catalog) == before


async def test_the_model_is_loaded_once_and_only_when_needed(catalog: asyncpg.Connection) -> None:
    loads: list[FakeEncoder] = []

    def load() -> FakeEncoder:
        loads.append(FakeEncoder())
        return loads[-1]

    await embed_products(catalog, LazyEncoder(load), chunk_size=3)
    assert len(loads) == 1
    await embed_products(catalog, LazyEncoder(load))
    assert len(loads) == 1


async def test_only_a_changed_text_is_embedded_again(catalog: asyncpg.Connection) -> None:
    await embed_products(catalog, FakeEncoder())
    # Not the loader, so embedding_hash is still there, but it no longer fits the text.
    await catalog.execute("UPDATE products SET title = 'Novel' WHERE id = 'D01'")
    await catalog.execute("UPDATE products SET price = price + 1")
    encoder = FakeEncoder()

    await embed_products(catalog, encoder)

    assert [text.split("\n")[0] for text in encoder.texts] == ["Novel"]


async def test_another_model_embeds_everything_again(catalog: asyncpg.Connection) -> None:
    await embed_products(catalog, FakeEncoder())

    result = await embed_products(
        catalog, FakeEncoder(), config=replace(EMBEDDING, revision="0" * 40)
    )

    assert result.embedded == PRODUCTS


async def test_a_stopped_run_is_finished_by_the_next(catalog: asyncpg.Connection) -> None:
    with pytest.raises(KeyboardInterrupt):
        await embed_products(catalog, FakeEncoder(fail_after=1), chunk_size=3)
    first = {key: value for key, value in (await stored(catalog)).items() if value[0]}
    assert len(first) == 3

    result = await embed_products(catalog, FakeEncoder(), chunk_size=3)

    assert result.embedded == PRODUCTS - 3
    rows = await stored(catalog)
    assert all(embedding and digest for embedding, digest in rows.values())
    assert first.items() <= rows.items()


# Reloads


def rewrite(folder: Path, table: str, key: str, column: int, value: str) -> None:
    """Change one cell of a clean file."""
    rows = [decode_row(line) for line in read_lines(table_file(folder, table))]
    changed = [(*row[:column], value, *row[column + 1 :]) if row[0] == key else row for row in rows]
    assert changed != rows
    write_lines(table_file(folder, table), map(encode_row, changed))


async def test_a_reload_keeps_the_embeddings_of_unchanged_texts(
    catalog: asyncpg.Connection, folder: Path
) -> None:
    await embed_products(catalog, FakeEncoder())
    before = await stored(catalog)
    rewrite(folder, "products", "D01", 1, "Novel")
    rewrite(folder, "products", "D02", 4, "123.45")  # The price is not part of the text.

    await load_catalog(catalog, folder)

    after = await stored(catalog)
    # The old vector stays until the next run, so search still finds the product.
    assert after.pop("D01") == (before.pop("D01")[0], None)
    assert after == before
    encoder = FakeEncoder()
    await embed_products(catalog, encoder)
    assert [text.split("\n")[0] for text in encoder.texts] == ["Novel"]


async def test_only_the_first_five_features_count(
    catalog: asyncpg.Connection, folder: Path
) -> None:
    six = [f"f{n}" for n in range(6)]
    rewrite(folder, "products", "D01", 3, json.dumps(six))
    await load_catalog(catalog, folder)
    await embed_products(catalog, FakeEncoder())
    before = await stored(catalog)

    rewrite(folder, "products", "D01", 3, json.dumps([*six[:5], "other"]))
    await load_catalog(catalog, folder)
    assert await stored(catalog) == before

    rewrite(folder, "products", "D01", 3, json.dumps([*six[:4], "other"]))
    await load_catalog(catalog, folder)
    assert (await stored(catalog))["D01"][1] is None


async def test_a_new_brand_name_clears_the_hash_but_a_new_brand_id_does_not(
    catalog: asyncpg.Connection, folder: Path
) -> None:
    await embed_products(catalog, FakeEncoder())
    before = await stored(catalog)
    products = [decode_row(line) for line in read_lines(table_file(folder, "products"))]
    brand = next(row[5] for row in products if row[5])
    assert brand is not None

    # Another number for the same brand, as when a new brand comes before it in the source.
    for table, column in (("brands", 0), ("products", 5)):
        rows = [decode_row(line) for line in read_lines(table_file(folder, table))]
        rows = [
            (*row[:column], "99", *row[column + 1 :]) if row[column] == brand else row
            for row in rows
        ]
        write_lines(table_file(folder, table), map(encode_row, rows))
    await load_catalog(catalog, folder)
    assert await stored(catalog) == before

    rewrite(folder, "brands", "99", 1, "Novel Brand")
    await load_catalog(catalog, folder)
    cleared = {key for key, (_, digest) in (await stored(catalog)).items() if digest is None}
    assert cleared == {row[0] for row in products if row[5] == brand}


# End to end


async def test_neighbors_come_from_the_index(catalog: asyncpg.Connection) -> None:
    await embed_products(catalog, FakeEncoder())
    # Two products with the same text are each other's nearest neighbor, with similarity 1.
    await catalog.execute(
        "UPDATE products t SET title = s.title, brand_id = s.brand_id, features = s.features"
        " FROM products s WHERE s.id = 'D01' AND t.id = 'D02'"
    )
    await embed_products(catalog, FakeEncoder())

    report = await find_neighbors(catalog, products=PRODUCTS, neighbors=3, seed=1)

    assert report == await find_neighbors(catalog, products=PRODUCTS, neighbors=3, seed=1)
    assert len(report.products) == PRODUCTS
    found = {item.id: item for item in report.products}
    assert found["D01"].neighbors[0].id == "D02"
    assert found["D01"].neighbors[0].similarity == pytest.approx(1, abs=1e-5)
    for item in report.products:
        scores = [neighbor.similarity for neighbor in item.neighbors]
        assert len(scores) == 3
        assert scores == sorted(scores, reverse=True)
        assert item.id not in {neighbor.id for neighbor in item.neighbors}
    assert found["D01"].title in format_report(report)


async def test_sanity_needs_embeddings(catalog: asyncpg.Connection) -> None:
    with pytest.raises(ValueError, match="make index"):
        await find_neighbors(catalog)
