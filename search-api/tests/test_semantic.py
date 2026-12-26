"""Semantic search on a real Postgres, with a fake model whose vectors depend on the words."""

import asyncio
import subprocess
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from cartwise_pipelines.embeddings.encoder import SentenceEncoder
from cartwise_shared.embeddings import EMBEDDING
from search_api.db import open_sessions
from search_api.search import semantic
from search_api.search.keyword import ENGLISH
from search_api.search.products import SearchFilters, SearchTimeout
from search_api.search.query import Term, parse_query, wanted_text
from search_api.search.semantic import load_encoder, open_embedder, semantic_search
from search_api.settings import Settings
from search_catalog import (
    CreateDatabase,
    FixtureProduct,
    connect,
    embed,
    fake_embedding,
    recorded,
    write_catalog,
)
from sentence_transformers import SentenceTransformer
from sentence_transformers.sentence_transformer.modules import Pooling, Transformer
from sqlalchemy import Text, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from transformers import BertConfig, BertModel, BertTokenizer

SMALL_CATEGORY = 3
SMALL_CATEGORY_IDS = {f"S{n:02}" for n in range(30)}


async def ids(session: AsyncSession, query: str, **filters: Any) -> list[str]:  # noqa: ANN401
    hits = await semantic_search(session, fake_embedding(query), SearchFilters(**filters))
    return [hit.product_id for hit in hits]


async def test_the_nearest_products_come_first(session: AsyncSession) -> None:
    hits = await semantic_search(session, fake_embedding("wireless earphones"))

    assert hits[0].product_id == "H1"
    assert len(hits) == 11  # Everything has some similarity.
    assert [hit.rank for hit in hits] == list(range(1, 12))
    scores = [hit.score for hit in hits]
    assert scores == sorted(scores, reverse=True)
    assert 0 <= scores[-1] < scores[0] <= 1


async def test_equal_scores_are_ordered_by_id(session: AsyncSession) -> None:
    hits = await semantic_search(session, fake_embedding("spanner"))

    assert [hit.product_id for hit in hits[:4]] == ["T1", "T2", "T3", "T4"]
    assert len({hit.score for hit in hits[:4]}) == 1


async def test_the_limit_keeps_the_nearest(session: AsyncSession) -> None:
    hits = await semantic_search(session, fake_embedding("wireless earphones"), limit=1)

    assert [hit.product_id for hit in hits] == ["H1"]


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"category_id": 1}, {"H1", "H2", "H3"}),  # The whole tree below Audio.
        ({"category_id": 99}, set()),
        ({"brand_id": 2}, {"H2", "B1"}),
        ({"min_price": Decimal("20.00")}, {"H1", "H2", "H3"}),
        ({"max_price": Decimal("5.00")}, {"H4"}),
        ({"min_rating": Decimal("4.5")}, {"H1", "H3"}),
        ({"category_id": 1, "brand_id": 1, "max_price": Decimal(30)}, {"H3"}),
    ],
)
@pytest.mark.parametrize("exact_limit", [semantic.EXACT_LIMIT, 0])
async def test_each_filter_applies(
    session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    exact_limit: int,
    filters: dict[str, Any],
    expected: set[str],
) -> None:
    monkeypatch.setattr(semantic, "EXACT_LIMIT", exact_limit)

    assert set(await ids(session, "headset", **filters)) == expected


async def test_the_setting_decides_how_many_candidates_the_index_scan_has(
    catalog_settings: Settings,
) -> None:
    settings = catalog_settings.model_copy(update={"search_ef_search": 321})

    async with open_sessions(settings) as sessions, sessions() as session:
        await ids(session, "headset")  # Loads pgvector, which checks the value.
        assert await session.scalar(text("SHOW hnsw.ef_search")) == "321"


# Exclusions


@pytest.mark.parametrize(
    ("query", "wanted", "excluded"),
    [
        ("quiet  keyboard", "quiet  keyboard", []),  # Unchanged without an exclusion.
        ("headset -gaming", "headset", ["gaming"]),
        ("-gaming headset -usb", "headset", ["gaming", "usb"]),
        ('desk -"gaming headset" lamp', "desk lamp", ['"gaming headset"']),
        ("wi-fi headset -blue-tooth", "wi-fi headset", ["blue-tooth"]),
        ("headset - gaming", "headset", ["gaming"]),
        ("headset --gaming -usb", "headset gaming", ["usb"]),
        ("glove or -steel", "glove", ["steel"]),
        ("glove -steel or mitten", "glove or mitten", ["steel"]),
        ("-gaming", "", ["gaming"]),
    ],
)
def test_the_excluded_words_are_separated(query: str, wanted: str, excluded: list[str]) -> None:
    alternatives = parse_query(query)

    assert wanted_text(query) == wanted
    assert [term.text for terms in alternatives for term in terms if term.excluded] == excluded


@pytest.mark.parametrize(
    "query",
    [
        "headset -gaming",
        "headset - gaming",
        "headset --gaming",
        "headset(-gaming)",
        "headset !gaming",
        'headset -"gaming microphone" stand',
        'headset -"gaming microphone',
        '"wireless headset"-gaming',
        "headset -wi-fi",
        "a or b -c or -d",
        "headset or!gaming",
        "headset OR gaming or",
        "or headset",
        "headset or or -gaming",
        "headset order -gaming",
        "headset -",
        "headset - or gaming",
        "headset -or gaming",
    ],
)
async def test_queries_are_split_as_postgres_does(session: AsyncSession, query: str) -> None:
    def write(term: Term) -> str:
        return f"-{term.text}" if term.excluded else term.text

    rebuilt = " or ".join(" ".join(map(write, terms)) for terms in parse_query(query))
    parsed = [cast(func.websearch_to_tsquery(ENGLISH, q), Text) for q in (query, rebuilt)]

    row = (await session.execute(select(*parsed))).one()
    original, copy = str(row[0]), str(row[1])
    assert copy == original.replace("!!", "")  # Postgres keeps a double negation.


@pytest.mark.parametrize(
    ("query", "missing"),
    [
        ("headset", set()),
        ("headset -gaming", {"H2"}),
        ("headset -games", {"H2"}),  # Another form of the word.
        ("headset -nitrile", {"F1"}),  # In the features.
        ("headset -acme -gaming", {"H1", "H2", "H3", "H4", "B2", "T1", "T2", "T3", "T4"}),
        ('headset -"gaming headset"', {"H2"}),
        ('headset -"headset gaming"', set()),
        ("headset -the", set()),
        # Like keyword search: an alternative may allow what another one excludes.
        ("fan or headset -gaming", set()),
        ("fan -gaming or headset -gaming", {"H2"}),
        ("fan -gaming or headset -nitrile", set()),
        ("the or headset -gaming", {"H2"}),  # Only a stop word, so not an alternative.
    ],
)
@pytest.mark.parametrize("exact_limit", [semantic.EXACT_LIMIT, 0])
async def test_excluded_words_are_a_filter(
    session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    exact_limit: int,
    query: str,
    missing: set[str],
) -> None:
    monkeypatch.setattr(semantic, "EXACT_LIMIT", exact_limit)
    everything = set(await ids(session, "headset"))

    hits = await semantic_search(
        session, fake_embedding(wanted_text(query)), exclude=parse_query(query)
    )

    assert everything - {hit.product_id for hit in hits} == missing


# Missing embeddings and slow searches


async def test_products_without_an_embedding_are_left_out(
    create_database: CreateDatabase, tmp_path: Path
) -> None:
    settings = await asyncio.to_thread(
        create_database, "search_unembedded", write_catalog(tmp_path / "clean")
    )

    async with open_sessions(settings) as sessions, sessions() as session:
        assert await ids(session, "headset") == []


async def test_a_slow_search_raises_search_timeout(catalog_settings: Settings) -> None:
    settings = catalog_settings.model_copy(update={"search_statement_timeout_ms": 100})
    blocker = await connect(catalog_settings)
    try:
        async with open_sessions(settings) as sessions, blocker.transaction():
            await blocker.execute("LOCK TABLE products")
            async with sessions() as session:
                with pytest.raises(SearchTimeout):
                    await semantic_search(session, fake_embedding("headset"))
    finally:
        await blocker.close()


# A narrow filter


@pytest.fixture(scope="module")
def crowded_settings(
    create_database: CreateDatabase, tmp_path_factory: pytest.TempPathFactory
) -> Settings:
    """1,000 headsets, and a category of 30 other products that are farther from "headset"."""
    headsets = [FixtureProduct(f"H{n:04}", f"Headset {n}") for n in range(1000)]
    small = [
        FixtureProduct(product_id, f"Torque Wrench {product_id}", category_id=SMALL_CATEGORY)
        for product_id in sorted(SMALL_CATEGORY_IDS)
    ]
    folder = write_catalog(tmp_path_factory.mktemp("crowded") / "clean", (*headsets, *small))
    settings = create_database("search_crowded", folder)
    asyncio.run(embed(settings))
    return settings


async def test_a_narrow_filter_returns_all_its_matches(crowded_settings: Settings) -> None:
    async with open_sessions(crowded_settings) as sessions, sessions() as session:
        assert not SMALL_CATEGORY_IDS & set(await ids(session, "headset"))
        found = await ids(session, "headset", category_id=SMALL_CATEGORY)

    assert set(found) == SMALL_CATEGORY_IDS


@pytest.mark.parametrize(("iterative_scan", "goes_on"), [("relaxed_order", True), ("off", False)])
async def test_the_index_scan_goes_on_until_the_filter_has_all_matches(
    crowded_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    iterative_scan: str,
    *,
    goes_on: bool,
) -> None:
    """Force the index, which broad filters use. A scan that finds too few is followed by an exact
    search, so a filter never loses its matches.

    A scan that is not iterative finds none here. An iterative one goes on and finds most or all:
    the index is built with random numbers, and sometimes the scan cannot reach every product.
    """
    assert semantic.SCAN_SETTINGS["hnsw.iterative_scan"] == "relaxed_order"
    monkeypatch.setitem(semantic.SCAN_SETTINGS, "hnsw.iterative_scan", iterative_scan)
    monkeypatch.setattr(semantic, "EXACT_LIMIT", 0)
    # Far fewer candidates than products; the default would cover this whole small catalog at once.
    settings = crowded_settings.model_copy(update={"search_ef_search": 100})
    async with open_sessions(settings) as sessions, sessions() as session:
        await session.execute(text("SET LOCAL enable_seqscan = off"))
        await session.execute(text("SET LOCAL enable_sort = off"))
        with recorded(await session.connection()) as sent:
            hits = await semantic_search(
                session,
                fake_embedding("headset"),
                SearchFilters(category_id=SMALL_CATEGORY),
                limit=len(SMALL_CATEGORY_IDS),
            )
        searches = [sent_ for sent_ in sent if "ORDER BY" in sent_[0] and "matches" not in sent_[0]]
        statement, parameters = searches[0]
        connection = await session.connection()
        plan = "\n".join(
            row[0]
            for row in await connection.exec_driver_sql(
                f"EXPLAIN (COSTS OFF) {statement}", parameters
            )
        )
        scanned = len((await connection.exec_driver_sql(statement, parameters)).all())

    assert "Index Scan using ix_products_embedding" in plan, plan
    assert (scanned > 0) == goes_on
    assert len(searches) == (1 if scanned == len(SMALL_CATEGORY_IDS) else 2)
    assert {hit.product_id for hit in hits} == SMALL_CATEGORY_IDS


# The model


async def test_the_embedder_loads_once_and_caches_queries() -> None:
    loads = 0
    encoded: list[str] = []

    def load() -> semantic.Encode:
        nonlocal loads
        loads += 1

        def encode(query: str) -> list[float]:
            encoded.append(query)
            return fake_embedding(query)

        return encode

    async with open_embedder(load, cache_size=2) as embed_query:
        assert loads == 1
        await asyncio.gather(*(embed_query("pad") for _ in range(5)))
        assert encoded == ["pad"]
        await embed_query("grip")
        await embed_query("pad")  # Used again, so "grip" is now the oldest.
        await embed_query("soft")
        await embed_query("pad")
        assert encoded == ["pad", "grip", "soft"]
        assert await embed_query("grip") == fake_embedding("grip")
        assert encoded == ["pad", "grip", "soft", "grip"]
    assert loads == 1


def test_query_and_product_vectors_come_from_the_same_model(tmp_path: Path) -> None:
    """A tiny model with random weights; the pipeline must agree on the text with the prefix."""
    words = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "query", "soft", "pad", "grip"]
    (tmp_path / "vocab.txt").write_text("\n".join(words), encoding="utf-8")
    BertTokenizer(str(tmp_path / "vocab.txt")).save_pretrained(tmp_path / "bert")
    bert = BertConfig(
        vocab_size=len(words),
        hidden_size=EMBEDDING.dimension,
        num_hidden_layers=1,
        num_attention_heads=2,
        intermediate_size=8,
        max_position_embeddings=16,
    )
    BertModel(bert).save_pretrained(tmp_path / "bert")
    modules = [
        Transformer(str(tmp_path / "bert")),
        Pooling(EMBEDDING.dimension, pooling_mode="cls"),
    ]
    SentenceTransformer(modules=modules, device="cpu").save(str(tmp_path / "st"))
    config = replace(
        EMBEDDING, model=str(tmp_path / "st"), query_prefix="query ", max_input_tokens=6
    )
    pipeline = SentenceEncoder(config, tmp_path, workers=1)

    encode = load_encoder(tmp_path, config)

    [with_prefix, without_prefix] = pipeline.encode(["query soft pad", "soft pad"])
    assert encode("soft pad") == pytest.approx(with_prefix.tolist(), abs=1e-5)
    assert encode("soft pad") != pytest.approx(without_prefix.tolist(), abs=1e-3)
    # Longer than max_input_tokens, so the last words do not count.
    assert encode("soft pad grip pad pad") == pytest.approx(encode("soft pad grip"), abs=1e-5)


def test_describing_the_app_does_not_load_pytorch() -> None:
    code = (
        "import sys; from search_api.main import create_app; create_app().openapi();"
        "sys.exit('torch' in sys.modules or 'sentence_transformers' in sys.modules)"
    )

    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0  # noqa: S603
