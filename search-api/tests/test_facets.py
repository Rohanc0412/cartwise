"""The facet counts of GET /search on a real Postgres and Redis.

`make test-search ARGS="-k facet"` selects these tests by the name of this file.
"""

import asyncio
import io
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from search_api.search import hybrid
from search_api.search.keyword import keyword_search
from search_api.search.products import Hit, SearchFilters, SearchTimeout
from search_api.settings import Settings
from search_catalog import (
    PRODUCTS,
    CreateDatabase,
    connect,
    embed,
    ids,
    running,
    search,
    warnings,
    write_catalog,
)
from sqlalchemy.ext.asyncio import AsyncSession

MODES = ["keyword", "semantic", "hybrid"]


def category_counts(body: dict[str, Any]) -> dict[str, int]:
    return {item["name"]: item["count"] for item in body["facets"]["categories"]}


def brand_counts(body: dict[str, Any]) -> dict[str, int]:
    return {item["name"]: item["count"] for item in body["facets"]["brands"]}


def price_counts(body: dict[str, Any]) -> list[int]:
    return [item["count"] for item in body["facets"]["prices"]]


def rating_counts(body: dict[str, Any]) -> list[int]:
    return [item["count"] for item in body["facets"]["ratings"]]


def clicks(facets: dict[str, Any]) -> Iterator[tuple[dict[str, Any], int]]:
    """Yield the filters behind every facet value, with its count."""
    for item in facets["categories"]:
        yield {"category_id": item["id"]}, item["count"]
    for item in facets["brands"]:
        yield {"brand_id": item["id"]}, item["count"]
    for item in facets["prices"]:
        limits = {name: item[name] for name in ("min_price", "max_price") if item[name]}
        yield limits, item["count"]
    for item in facets["ratings"]:
        yield {"min_rating": item["min_rating"]}, item["count"]


# Counts


def test_the_counts_match_a_count_by_hand(client: TestClient) -> None:
    """The words are in H1 to H4. H1 costs exactly 50.00, the lower end of a bucket."""
    body = search(client, "wireless headset", mode="keyword")

    assert body["total"] == 4
    assert body["facets"] == {
        "categories": [
            {"id": 1, "name": "Audio", "parent_id": None, "count": 3},
            {"id": 2, "name": "Headsets", "parent_id": 1, "count": 2},
            {"id": 4, "name": "Tools", "parent_id": None, "count": 1},
            {"id": 3, "name": "Gaming", "parent_id": 2, "count": 1},
        ],
        "brands": [
            {"id": 1, "name": "Acme", "count": 3},
            {"id": 2, "name": "Zephyr", "count": 1},
        ],
        "prices": [
            {"min_price": None, "max_price": "24.99", "count": 2},
            {"min_price": "25.00", "max_price": "49.99", "count": 0},
            {"min_price": "50.00", "max_price": "99.99", "count": 2},
            {"min_price": "100.00", "max_price": "199.99", "count": 0},
            {"min_price": "200.00", "max_price": None, "count": 0},
        ],
        "ratings": [
            {"min_rating": 4, "count": 2},
            {"min_rating": 3, "count": 4},
            {"min_rating": 2, "count": 4},
        ],
    }


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_the_other_modes_count_what_they_find(client: TestClient, mode: str) -> None:
    """Semantic search finds the whole catalog of 11 products; F1 has no brand."""
    body = search(client, "wireless headset", mode=mode, limit=2)

    assert body["total"] == 11
    assert category_counts(body) == {"Audio": 3, "Headsets": 2, "Gaming": 1, "Tools": 8}
    assert brand_counts(body) == {"Acme": 8, "Zephyr": 2}
    assert price_counts(body) == [9, 0, 2, 0, 0]
    assert rating_counts(body) == [9, 11, 11]


def test_excluded_products_are_not_counted(client: TestClient) -> None:
    body = search(client, "headset -gaming")

    assert body["total"] == 10
    assert category_counts(body) == {"Audio": 2, "Headsets": 1, "Tools": 8}


def test_a_search_without_results_counts_nothing(client: TestClient) -> None:
    body = search(client, "-gaming")

    assert body["total"] == 0
    assert body["facets"]["categories"] == body["facets"]["brands"] == []
    assert price_counts(body) == [0, 0, 0, 0, 0]
    assert rating_counts(body) == [0, 0, 0]
    assert body["degraded"] is False


def test_only_the_20_biggest_brands_are_listed(
    create_database: CreateDatabase, tmp_path: Path
) -> None:
    """Brand 22 has two products and the others one, so equal counts are ordered by name."""
    products = [
        replace(PRODUCTS[0], id=f"P{number}", brand_id=min(number, 22)) for number in range(1, 24)
    ]
    settings = create_database(
        "facet_brands",
        write_catalog(
            tmp_path / "clean", tuple(products), {n: f"Brand {n:02}" for n in range(1, 23)}
        ),
    )

    with running(settings) as client:
        body = search(client, "headset", mode="keyword")

    expected = {"Brand 22": 2} | {f"Brand {n:02}": 1 for n in range(1, 20)}
    assert list(brand_counts(body).items()) == list(expected.items())


def test_only_the_20_biggest_categories_are_listed(
    create_database: CreateDatabase, tmp_path: Path
) -> None:
    """30 categories below one that has no products itself, which comes before equal ones."""
    categories = (
        ("100", "Zoo", None, "Zoo"),
        ("101", "Zebras", "100", "Zoo > Zebras"),
        *((str(n), f"C{n:02}", "101", f"Zoo > Zebras > C{n:02}") for n in range(1, 31)),
    )
    # C30 has three products and each of the others one.
    products = tuple(
        replace(PRODUCTS[0], id=f"P{number}", category_id=min(number, 30))
        for number in range(1, 33)
    )
    settings = create_database(
        "facet_categories", write_catalog(tmp_path / "clean", products, categories=categories)
    )

    with running(settings) as client:
        body = search(client, "headset", mode="keyword")

    expected = {"Zoo": 32, "Zebras": 32, "C30": 3} | {f"C{n:02}": 1 for n in range(1, 18)}
    assert list(category_counts(body).items()) == list(expected.items())
    assert len(expected) == 20


# Filters


def test_a_facet_ignores_only_its_own_filter(client: TestClient) -> None:
    body = search(client, "wireless headset", mode="keyword", brand_id=1, max_price="24.99")

    assert set(ids(body)) == {"H3", "H4"}
    assert body["total"] == 2
    assert category_counts(body) == {"Audio": 1, "Tools": 1}
    assert brand_counts(body) == {"Acme": 2}  # Zephyr has nothing in this price range.
    assert price_counts(body) == [2, 0, 1, 0, 0]  # H1 of the same brand costs 50.00.
    assert rating_counts(body) == [1, 2, 2]


def test_other_values_of_an_active_filter_stay_visible(client: TestClient) -> None:
    everything = search(client, "wireless headset", mode="keyword")

    for filters, facet in (
        ({"category_id": 3}, "categories"),
        ({"brand_id": 2}, "brands"),
        ({"min_price": "50.00", "max_price": "99.99"}, "prices"),
        ({"min_rating": 4}, "ratings"),
    ):
        filtered = search(client, "wireless headset", mode="keyword", **filters)
        assert filtered["total"] < everything["total"]
        assert filtered["facets"][facet] == everything["facets"][facet]


OWN_FILTERS = ({"category_id"}, {"brand_id"}, {"min_price", "max_price"}, {"min_rating"})


def after_click(active: dict[str, Any], clicked: dict[str, Any]) -> dict[str, Any]:
    """Replace the filters of the clicked facet and keep the others."""
    [own] = [names for names in OWN_FILTERS if names & clicked.keys()]
    return {name: value for name, value in active.items() if name not in own} | clicked


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("active", [{}, {"brand_id": 1}, {"category_id": 1, "min_rating": 4}])
@pytest.mark.parametrize("candidates", [3, 1000])
def test_a_click_returns_at_least_the_count(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    active: dict[str, Any],
    candidates: int,
) -> None:
    """With 3 candidates per side the counts are too low, but never too high."""
    monkeypatch.setattr(hybrid, "CANDIDATES_PER_SIDE", candidates)
    body = search(client, "wireless headset", mode=mode, **active)

    for clicked, count in clicks(body["facets"]):
        after = search(client, "wireless headset", mode=mode, **after_click(active, clicked))
        assert after["total"] == len(after["items"])
        assert after["total"] >= count, clicked
        if candidates == 1000:  # More than the catalog has, so nothing is missing.
            assert after["total"] == count, clicked


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_a_filter_that_does_not_fit_the_query_still_finds_its_products(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """The 2 nearest products are wrenches, but the filters must not choose among only these."""
    monkeypatch.setattr(hybrid, "CANDIDATES_PER_SIDE", 2)
    assert not {"H1", "H2"} & set(ids(search(client, "torque wrench", mode=mode)))

    body = search(client, "torque wrench", mode=mode, category_id=2)

    assert set(ids(body)) == {"H1", "H2"}
    assert body["total"] == 2


def test_only_active_facets_need_another_search(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    searched: list[set[str]] = []
    original = keyword_search

    async def record(
        session: AsyncSession,
        query: str,
        filters: SearchFilters,
        *args: Any,  # noqa: ANN401
        **options: Any,  # noqa: ANN401
    ) -> list[Hit]:
        searched.append(set(filters.model_dump(exclude_none=True)))
        return await original(session, query, filters, *args, **options)

    monkeypatch.setattr(hybrid, "keyword_search", record)

    search(client, "headset", mode="keyword")
    assert searched == [set()]

    searched.clear()
    search(client, "headset", mode="keyword", min_price=5, max_price=90, brand_id=1)
    assert sorted(searched, key=len) == [
        {"brand_id"},
        {"min_price", "max_price"},
        {"brand_id", "min_price", "max_price"},
    ]

    searched.clear()  # The facets are in the cache now.
    search(client, "headset", mode="keyword", min_price=5, max_price=90, brand_id=1)
    assert searched == [{"brand_id", "min_price", "max_price"}]


# Timeouts and the cache


async def test_a_facet_timeout_returns_the_results_without_facets(
    catalog_settings: Settings, log: io.StringIO
) -> None:
    """Only the facets read the brands."""
    settings = catalog_settings.model_copy(update={"search_statement_timeout_ms": 200})
    blocker = await connect(catalog_settings)
    try:
        with running(settings) as client:
            async with blocker.transaction():
                await blocker.execute("LOCK TABLE brands")
                slow = search(client, "wireless headset", brand_id=1)
            after = search(client, "wireless headset", brand_id=1)
    finally:
        await blocker.close()

    assert slow["facets"] is None
    assert slow["degraded"] is True
    assert (slow["items"], slow["total"]) == (after["items"], after["total"])
    assert [warning["message"] for warning in warnings(log)] == ["facets timed out"]
    # The failure was not cached.
    assert after["degraded"] is False
    assert brand_counts(after) == {"Acme": 8, "Zephyr": 2}


async def test_repeated_facets_come_from_the_cache(catalog_settings: Settings) -> None:
    blocker = await connect(catalog_settings)
    try:
        with running(catalog_settings) as client:
            first = search(client, "wireless headset", min_price="20")
            async with blocker.transaction():
                await blocker.execute("LOCK TABLE brands")
                same = search(client, " Wireless  HEADSET ", min_price="20.00", limit=1)
                # Each of these has other counts, so it must not get the cached ones.
                others = [
                    search(client, "wireless headset", **params)
                    for params in ({"min_price": "21"}, {"min_price": "20", "mode": "keyword"})
                ]
                others.append(search(client, "wireless headset -gaming", min_price="20"))
    finally:
        await blocker.close()

    assert same["facets"] == first["facets"]
    assert same["degraded"] is False
    assert [other["facets"] for other in others] == [None, None, None]


async def test_a_timeout_of_the_extra_search_keeps_the_results(
    catalog_settings: Settings, log: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = keyword_search

    async def slow_without_filters(
        session: AsyncSession,
        query: str,
        filters: SearchFilters,
        *args: Any,  # noqa: ANN401
        **options: Any,  # noqa: ANN401
    ) -> list[Hit]:
        if filters == SearchFilters():
            raise SearchTimeout("test")
        return await original(session, query, filters, *args, **options)

    with running(catalog_settings) as client:
        with monkeypatch.context() as patch:
            patch.setattr(hybrid, "keyword_search", slow_without_filters)
            slow = search(client, "wireless headset", mode="keyword", brand_id=2)
        after = search(client, "wireless headset", mode="keyword", brand_id=2)

    assert ids(slow) == ["H2"]
    assert (slow["facets"], slow["degraded"]) == (None, True)
    assert "facets timed out" in [warning["message"] for warning in warnings(log)]
    assert brand_counts(after) == {"Acme": 3, "Zephyr": 1}


def test_facets_of_a_degraded_search_are_not_cached(
    create_database: CreateDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They count fewer candidates than the next search has."""
    settings = create_database("facet_degraded", write_catalog(tmp_path / "clean"))
    asyncio.run(embed(settings))

    async def too_slow(*_: object, **__: object) -> None:
        raise SearchTimeout("test")

    with running(settings) as client:
        with monkeypatch.context() as patch:
            patch.setattr(hybrid, "semantic_search", too_slow)
            degraded = search(client, "wireless headset")
        after = search(client, "wireless headset")
        with monkeypatch.context() as patch:
            patch.setattr(hybrid, "semantic_search", too_slow)
            again = search(client, "wireless headset")

    assert (degraded["degraded"], degraded["total"]) == (True, 4)
    assert sum(price_counts(degraded)) == 4
    assert (after["total"], sum(price_counts(after))) == (11, 11)
    assert (again["total"], sum(price_counts(again))) == (4, 4)


def test_facets_work_without_redis(
    catalog_settings: Settings, client: TestClient, log: io.StringIO, closed_port: int
) -> None:
    settings = catalog_settings.model_copy(update={"redis_port": closed_port})
    with running(settings) as uncached:
        bodies = [search(uncached, "wireless headset") for _ in range(2)]

    assert bodies == [search(client, "wireless headset")] * 2
    assert {warning["message"] for warning in warnings(log)} == {"cache unavailable"}
