"""GET /autocomplete on a real Postgres and Redis.

`make test-search ARGS="-k autocomplete"` selects these tests by the name of this file.
"""

import io
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from search_api.db import open_sessions
from search_api.search.autocomplete import SIMILAR_MATCHES, USE_INDEXES, category_url
from search_api.settings import Settings
from search_catalog import (
    CATEGORIES,
    CreateDatabase,
    FixtureProduct,
    connect,
    running,
    warnings,
    write_catalog,
)
from sqlalchemy import text

PRODUCTS = (
    FixtureProduct("W1", "Wire Brush", rating_count=5),
    FixtureProduct("W2", "Wire Stripper", rating_count=50),
    FixtureProduct("C1", "Copper Wire Rope", rating_count=9000),
    FixtureProduct("D1", "Torque Wrench", rating_count=7),
    FixtureProduct("D2", "Torque Wrench", rating_count=8),
    *(FixtureProduct(f"M{n}", f"Magnet Size {n}", rating_count=n) for n in range(1, 11)),
    FixtureProduct("X1", "100% Cotton Rag"),
    FixtureProduct("X2", "100 Cotton Swabs"),
    FixtureProduct("B1", "B2B Catalog"),
    # Enough products for the menu of the storefront: 20, also when a category below has some.
    *(FixtureProduct(f"F5{n}", f"Filler {n}", category_id=5) for n in range(12)),
    *(FixtureProduct(f"F9{n}", f"Filler {n}", category_id=9) for n in range(8)),
    *(FixtureProduct(f"F8{n}", f"Filler {n}", category_id=8) for n in range(20)),
    *(FixtureProduct(f"F6{n}", f"Filler {n}", category_id=6) for n in range(20)),
    *(FixtureProduct(f"F7{n}", f"Filler {n}", category_id=7) for n in range(20)),
    *(FixtureProduct(f"F10{n}", f"Filler {n}", category_id=10) for n in range(19)),
)
BRANDS = {1: "Acme", 2: "Wiremold & Co", 3: "Magna"}
EXTRA_CATEGORIES = (
    ("5", "Wire & Cable", "4", "Tools > Wire & Cable"),
    ("6", "B2B", None, "B2B"),
    ("7", "Persona Template", None, "Persona Template"),
    ("8", "Magnets", "4", "Tools > Magnets"),
    ("9", "Spools", "5", "Tools > Wire & Cable > Spools"),
    ("10", "Wire Racks", "4", "Tools > Wire Racks"),
)


@pytest.fixture(scope="module")
def settings(create_database: CreateDatabase, tmp_path_factory: pytest.TempPathFactory) -> Settings:
    folder = tmp_path_factory.mktemp("a") / "clean"
    return create_database(
        "autocomplete", write_catalog(folder, PRODUCTS, BRANDS, CATEGORIES + EXTRA_CATEGORIES)
    )


@pytest.fixture(scope="module")
def client(settings: Settings) -> Iterator[TestClient]:
    with running(settings) as client:
        yield client


def suggest(client: TestClient, q: str) -> list[dict[str, Any]]:
    response = client.get("/autocomplete", params={"q": q})
    assert response.status_code == 200, response.text
    body: list[dict[str, Any]] = response.json()
    return body


def labels(client: TestClient, q: str) -> list[str]:
    return [item["label"] for item in suggest(client, q)]


def test_prefix_matches_come_first_with_their_urls(client: TestClient) -> None:
    """The types take turns. "Copper Wire Rope" has far more ratings but only contains the word."""
    assert suggest(client, "wire") == [
        {"type": "category", "label": "Wire & Cable", "url": "/c/5-wire-cable"},
        {
            "type": "brand",
            "label": "Wiremold & Co",
            "url": "/search?q=Wiremold+%26+Co&brand=2",
        },
        {"type": "product", "label": "Wire Stripper", "url": "/p/W2"},
        {"type": "product", "label": "Wire Brush", "url": "/p/W1"},
        {"type": "product", "label": "Copper Wire Rope", "url": "/p/C1"},
    ]


def test_there_are_at_most_8_suggestions_of_all_types(client: TestClient) -> None:
    suggestions = suggest(client, "magn")

    assert len(suggestions) == 8
    assert [item["type"] for item in suggestions[:3]] == ["category", "brand", "product"]
    assert suggestions[2]["label"] == "Magnet Size 10"  # The one with the most ratings.


@pytest.mark.parametrize("q", ["torqe wrench", "wrench", "TORQUE"])
def test_typos_later_words_and_capitals_are_found(client: TestClient, q: str) -> None:
    """Two products have this title; the one with more ratings is enough."""
    assert suggest(client, q) == [{"type": "product", "label": "Torque Wrench", "url": "/p/D2"}]


def test_the_wildcards_of_like_are_normal_characters(client: TestClient) -> None:
    assert labels(client, "100%")[0] == "100% Cotton Rag"
    assert "Wire Brush" not in labels(client, "w_re")
    assert suggest(client, "wire\\") is not None
    assert labels(client, "%%") == []


@pytest.mark.parametrize("q", ["b2b", "persona template", "wire racks", "spools"])
def test_categories_that_the_menu_hides_are_not_suggested(client: TestClient, q: str) -> None:
    """Junk names, and fewer than 20 products: Wire Racks has 19 and Spools 8. Wire & Cable has 12
    and is suggested (see above) because of the 8 in Spools below it."""
    assert not [item for item in suggest(client, q) if item["type"] == "category"]


@pytest.mark.parametrize("q", ["", "w", " w ", "x" * 101, "null \x00"])
def test_too_short_and_too_long_queries_are_invalid(client: TestClient, q: str) -> None:
    response = client.get("/autocomplete", params={"q": q})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_the_shortest_and_longest_queries_work(client: TestClient) -> None:
    assert "Wire Stripper" in labels(client, "wi")
    assert labels(client, "x" * 100) == []


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("Tapes, Adhesives & Sealants", "-tapes-adhesives-sealants"),
        ("  Café & Bar ", "-cafe-bar"),
        ("3D Printers", "-3d-printers"),
        ("&", ""),
    ],
)
def test_the_slug_follows_the_rule_of_the_storefront(name: str, slug: str) -> None:
    """The same cases as in storefront/src/lib/categories.test.ts."""
    assert category_url(85, name) == f"/c/85{slug}"


async def test_a_timeout_returns_nothing(settings: Settings, log: io.StringIO) -> None:
    blocker = await connect(settings)
    try:
        with running(settings.model_copy(update={"search_statement_timeout_ms": 200})) as client:
            async with blocker.transaction():
                await blocker.execute("LOCK TABLE brands")
                slow = client.get("/autocomplete", params={"q": "wire"})
            after = suggest(client, "wire")
    finally:
        await blocker.close()

    assert (slow.status_code, slow.json()) == (200, [])
    assert float(slow.headers["x-response-time-ms"]) < 1000
    assert [warning["message"] for warning in warnings(log)] == ["autocomplete timed out"]
    assert len(after) == 5  # The failure was not cached.


async def test_a_repeated_query_comes_from_the_cache(
    settings: Settings, client: TestClient
) -> None:
    first = suggest(client, "wire")
    blocker = await connect(settings)
    try:
        async with blocker.transaction():
            await blocker.execute("LOCK TABLE brands")
            assert suggest(client, " WIRE ") == first
            assert suggest(client, "wir") == []  # Not cached, so it times out.
    finally:
        await blocker.close()


def test_autocomplete_works_without_redis(
    settings: Settings, client: TestClient, log: io.StringIO, closed_port: int
) -> None:
    with running(settings.model_copy(update={"redis_port": closed_port})) as uncached:
        assert suggest(uncached, "wire") == suggest(uncached, "wire") == suggest(client, "wire")

    assert {warning["message"] for warning in warnings(log)} == {"cache unavailable"}


async def test_similar_titles_come_from_the_trigram_index(settings: Settings) -> None:
    """Without it, Postgres compares title after title, which is slow in the full catalog."""
    async with open_sessions(settings) as sessions, sessions() as session:
        await session.execute(USE_INDEXES)
        plan = "\n".join(
            await session.scalars(
                text(f"EXPLAIN {SIMILAR_MATCHES.text}"),
                {"q": "wire", "listed": [5], "limit": 8, "names": 8},
            )
        )

    assert "ix_products_title_trgm" in plan
    assert "ix_brands_name_trgm" in plan
    assert "Seq Scan on products" not in plan


def test_autocomplete_is_fast_on_a_small_catalog(client: TestClient) -> None:
    """Catches a slow code path. The real catalog is measured in docs/results.md."""
    suggest(client, "wire")
    times = sorted(
        float(client.get("/autocomplete", params={"q": f"wire {n}"}).headers["x-response-time-ms"])
        for n in range(40)
    )

    assert times[37] < 50, times  # The 95th percentile.
