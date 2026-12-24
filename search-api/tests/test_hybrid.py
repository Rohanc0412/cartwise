"""GET /search on a real Postgres: every mode, filters, timeouts and errors.

`make test-search ARGS="-k 'rrf or hybrid'"` selects these tests by the name of this file.
"""

import asyncio
import io
import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from search_api.logs import JsonFormatter
from search_api.main import create_app
from search_api.search.semantic import Encode
from search_api.settings import Settings
from search_catalog import (
    CreateDatabase,
    connect,
    embed,
    execute,
    fake_embedding,
    write_catalog,
)

EVERYTHING = {"H1", "H2", "H3", "H4", "B1", "B2", "F1", "T1", "T2", "T3", "T4"}
# Every product matches, so Postgres ranks the whole catalog.
BROAD_QUERY = "nitrile or -steel"


def load_fake(_models_dir: Path) -> Encode:
    return fake_embedding


@contextmanager
def running(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings, load_encoder=load_fake)) as client:
        yield client


@pytest.fixture(scope="module")
def client(catalog_settings: Settings) -> Iterator[TestClient]:
    with running(catalog_settings) as client:
        yield client


@pytest.fixture
def log() -> Iterator[io.StringIO]:
    """The log output of search-api as text."""
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("search_api")
    logger.addHandler(handler)
    yield output
    logger.removeHandler(handler)


def search(client: TestClient, q: str, **params: Any) -> dict[str, Any]:  # noqa: ANN401
    response = client.get("/search", params={"q": q, **params})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def ids(body: dict[str, Any]) -> list[str]:
    return [item["id"] for item in body["items"]]


# Modes


def test_keyword_mode_needs_the_words(client: TestClient) -> None:
    body = search(client, "wireless headset", mode="keyword")

    assert ids(body)[0] == "H1"
    assert set(ids(body)) == {"H1", "H2", "H3", "H4"}
    assert ids(search(client, "earphones", mode="keyword")) == []


def test_semantic_mode_finds_other_words(client: TestClient) -> None:
    body = search(client, "wireless earphones", mode="semantic")

    assert ids(body)[0] == "H1"
    assert set(ids(body)) == EVERYTHING


def test_hybrid_mode_is_the_default_and_fuses_both(client: TestClient) -> None:
    body = search(client, "zephyr fan", debug=True)

    assert body == search(client, "zephyr fan", mode="hybrid", debug=True)
    assert body["degraded"] is False
    assert set(ids(body)) == EVERYTHING  # From semantic search; keyword search finds B1 and B2.
    assert ids(body)[0] == "B1"
    keyword = ids(search(client, "zephyr fan", mode="keyword"))
    semantic = ids(search(client, "zephyr fan", mode="semantic"))
    for item in body["items"]:
        expected = sum(
            1 / (61 + ranking.index(item["id"]))
            for ranking in (keyword, semantic)
            if item["id"] in ranking
        )
        assert item["scores"]["fused"] == pytest.approx(expected)
    fused = [item["scores"]["fused"] for item in body["items"]]
    assert fused == sorted(fused, reverse=True)


def test_reranked_mode_is_not_there_yet(client: TestClient) -> None:
    response = client.get("/search", params={"q": "headset", "mode": "reranked"})

    assert response.status_code == 501
    assert response.json()["error"]["code"] == "not_implemented"


# Answers


def test_items_have_what_a_product_card_shows(
    create_database: CreateDatabase, tmp_path: Path
) -> None:
    settings = create_database("search_images", write_catalog(tmp_path / "clean"))
    asyncio.run(
        execute(
            settings,
            "INSERT INTO product_images (product_id, position, url)"
            " VALUES ('H1', 1, 'https://img/second'), ('H1', 0, 'https://img/first')",
        )
    )

    with running(settings) as client:
        with_image, *others = search(client, "wireless headset")["items"]

    assert with_image == {
        "id": "H1",
        "title": "Wireless Headset",
        "price": "50.00",
        "image_url": "https://img/first",
        "average_rating": 4.5,
        "rating_count": 10,
        "scores": None,
    }
    assert {item["image_url"] for item in others} == {None}


def test_hybrid_debug_shows_the_scores_of_both_sides(client: TestClient) -> None:
    items = {item["id"]: item for item in search(client, "wireless headset", debug=True)["items"]}

    scores = items["H1"]["scores"]
    assert scores["keyword"]["rank"] == scores["semantic"]["rank"] == 1
    assert scores["keyword"]["score"] > 0
    assert 0 < scores["semantic"]["score"] <= 1
    assert scores["fused"] == pytest.approx(2 / 61)
    assert items["B2"]["scores"]["keyword"] is None


@pytest.mark.parametrize("mode", ["keyword", "semantic"])
def test_debug_shows_only_the_side_that_ran(client: TestClient, mode: str) -> None:
    [item] = search(client, "wireless headset", mode=mode, debug=True, limit=1)["items"]

    ran = {name for name, value in item["scores"].items() if value is not None}
    assert ran == {mode}


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
def test_pages_follow_each_other(client: TestClient, mode: str) -> None:
    everything = ids(search(client, "wireless headset", mode=mode))
    pages = [
        ids(search(client, "wireless headset", mode=mode, limit=3, offset=offset))
        for offset in range(0, 15, 3)
    ]

    assert [product_id for page in pages for product_id in page] == everything
    assert pages[-1] == []


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"category_id": 1}, {"H1", "H2", "H3"}),
        ({"brand_id": 2, "min_price": "20"}, {"H2"}),
        ({"min_price": "10.00", "max_price": "50.00", "min_rating": "4.5"}, {"H1", "H3"}),
        ({"category_id": 99}, set()),
    ],
)
def test_filters_apply_to_both_sides(
    client: TestClient, mode: str, filters: dict[str, Any], expected: set[str]
) -> None:
    """Every expected product matches the words, so each side alone must return exactly these."""
    body = search(client, "wireless headset", mode=mode, debug=True, **filters)

    assert set(ids(body)) == expected
    if mode == "hybrid":
        assert all(item["scores"]["keyword"] for item in body["items"])
        assert all(item["scores"]["semantic"] for item in body["items"])


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
def test_excluded_words_never_come_back(client: TestClient, mode: str) -> None:
    def titles(q: str) -> list[str]:
        return [item["title"].lower() for item in search(client, q, mode=mode)["items"]]

    without = titles("headset -gaming")

    assert any("gaming" in title for title in titles("headset"))
    assert "wireless headset" in without
    assert not [title for title in without if "gaming" in title]


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
def test_only_exclusions_find_nothing(client: TestClient, mode: str) -> None:
    assert ids(search(client, "-gaming", mode=mode)) == []


def test_the_model_does_not_see_the_excluded_words(catalog_settings: Settings) -> None:
    encoded: list[str] = []

    def load(_models_dir: Path) -> Encode:
        def encode(query: str) -> list[float]:
            encoded.append(query)
            return fake_embedding(query)

        return encode

    with TestClient(create_app(catalog_settings, load_encoder=load)) as client:
        search(client, "wireless headset -gaming")

    assert encoded == ["wireless headset"]


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"q": "  "},
        {"q": "null \x00 byte"},
        {"q": "x" * 501},
        {"q": "fan", "mode": "magic"},
        {"q": "fan", "limit": 0},
        {"q": "fan", "limit": 101},
        {"q": "fan", "offset": -1},
        {"q": "fan", "brand": 2},
    ],
)
def test_invalid_requests_use_the_error_schema(client: TestClient, params: dict[str, Any]) -> None:
    response = client.get("/search", params=params)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_the_response_time_is_in_a_header(client: TestClient) -> None:
    started = time.perf_counter()
    response = client.get(
        "/search", params={"q": "fan"}, headers={"Origin": "http://localhost:3100"}
    )
    elapsed = (time.perf_counter() - started) * 1000

    assert 0 < float(response.headers["x-response-time-ms"]) <= elapsed
    # Without this header the storefront could not read it.
    assert response.headers["access-control-expose-headers"] == "X-Response-Time-Ms"


def test_hybrid_search_is_fast_on_a_small_catalog(client: TestClient) -> None:
    """Catches a slow code path, such as a new connection per request. The real catalog is
    measured in docs/results.md."""
    search(client, "wireless headset")
    times = sorted(
        float(
            client.get("/search", params={"q": f"wireless headset {n}"}).headers[
                "x-response-time-ms"
            ]
        )
        for n in range(40)
    )

    assert times[37] < 200, times  # The 95th percentile.


# Timeouts


@pytest.fixture(scope="module")
def slow_keyword_settings(
    create_database: CreateDatabase, tmp_path_factory: pytest.TempPathFactory
) -> Settings:
    """Ranking a match takes 60 ms, so a query that matches all 11 products takes 660 ms."""
    settings = create_database(
        "search_slow_keyword", write_catalog(tmp_path_factory.mktemp("k") / "clean")
    )
    asyncio.run(embed(settings))
    asyncio.run(
        execute(
            settings,
            """
            CREATE FUNCTION public.ts_rank_cd(vector tsvector, query tsquery, mode integer)
            RETURNS real LANGUAGE plpgsql AS $$
            BEGIN
                PERFORM pg_sleep(0.06);
                RETURN pg_catalog.ts_rank_cd(vector, query, mode);
            END $$
            """,
            # Postgres then finds this function before its own.
            "ALTER DATABASE search_slow_keyword SET search_path = public, pg_catalog",
        )
    )
    return settings.model_copy(update={"search_statement_timeout_ms": 400})


@pytest.fixture(scope="module")
def slow_semantic_settings(
    create_database: CreateDatabase, tmp_path_factory: pytest.TempPathFactory
) -> Settings:
    """Comparing two vectors takes 60 ms."""
    settings = create_database(
        "search_slow_semantic", write_catalog(tmp_path_factory.mktemp("s") / "clean")
    )
    asyncio.run(embed(settings))
    asyncio.run(
        execute(
            settings,
            """
            CREATE OR REPLACE FUNCTION cosine_distance(vector, vector)
            RETURNS double precision LANGUAGE plpgsql AS $$
            BEGIN
                PERFORM pg_sleep(0.06);
                RETURN 0.5;
            END $$
            """,
        )
    )
    return settings.model_copy(update={"search_statement_timeout_ms": 400})


def warnings(log: io.StringIO) -> list[dict[str, Any]]:
    entries = [json.loads(line) for line in log.getvalue().splitlines()]
    return [entry for entry in entries if entry["level"] == "warning"]


def test_hybrid_returns_the_semantic_side_when_a_broad_query_times_out(
    slow_keyword_settings: Settings, log: io.StringIO
) -> None:
    with running(slow_keyword_settings) as client:
        body = search(client, BROAD_QUERY, debug=True)
        [warning] = warnings(log)
        # The connection of the failed search is usable again, and a narrow query is fast enough.
        after = [search(client, "nitrile", debug=True) for _ in range(6)]

    assert body["degraded"] is True
    assert set(ids(body)) == EVERYTHING
    assert ids(body)[0] == "F1"
    assert all(item["scores"]["keyword"] is None for item in body["items"])
    assert (warning["side"], warning["mode"]) == ("keyword", "hybrid")
    assert not any(other["degraded"] for other in after)
    assert after[0]["items"][0]["scores"]["keyword"]["rank"] == 1


def test_hybrid_returns_the_keyword_side_when_the_semantic_side_times_out(
    slow_semantic_settings: Settings, log: io.StringIO
) -> None:
    with running(slow_semantic_settings) as client:
        body = search(client, "wireless headset")

    assert body["degraded"] is True
    assert set(ids(body)) == {"H1", "H2", "H3", "H4"}
    assert [warning["side"] for warning in warnings(log)] == ["semantic"]


def test_a_single_mode_that_times_out_is_an_error(slow_keyword_settings: Settings) -> None:
    with running(slow_keyword_settings) as client:
        response = client.get("/search", params={"q": BROAD_QUERY, "mode": "keyword"})
        semantic = search(client, BROAD_QUERY, mode="semantic")

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "search_timeout"
    assert semantic["degraded"] is False


async def test_hybrid_is_an_error_when_both_sides_time_out(
    catalog_settings: Settings, log: io.StringIO
) -> None:
    settings = catalog_settings.model_copy(update={"search_statement_timeout_ms": 100})
    blocker = await connect(catalog_settings)
    try:
        with running(settings) as client:
            async with blocker.transaction():
                await blocker.execute("LOCK TABLE products")
                failed = client.get("/search", params={"q": "headset"})
            recovered = client.get("/search", params={"q": "headset"})
    finally:
        await blocker.close()

    assert failed.status_code == 504
    assert failed.json()["error"]["code"] == "search_timeout"
    assert failed.headers["x-response-time-ms"]
    assert {warning["side"] for warning in warnings(log)} == {"keyword", "semantic"}
    assert recovered.status_code == 200
    assert recovered.json()["degraded"] is False
