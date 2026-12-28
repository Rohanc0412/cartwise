"""The sort of GET /search: it returns the most relevant products, whatever the mode."""

import asyncio
import io
from collections.abc import Sequence

import pytest
from cartwise_shared.ranking import FEATURES
from fastapi.testclient import TestClient
from search_api.main import create_app
from search_api.search import hybrid
from search_api.search.products import SearchTimeout
from search_api.settings import Settings
from search_catalog import (
    CreateDatabase,
    FixtureProduct,
    embed,
    ids,
    load_fake,
    running,
    search,
    warnings,
    write_catalog,
)

# The four products that contain both words.
QUERY = "wireless headset"


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        ("price_asc", ["H4", "H3", "H1", "H2"]),
        ("price_desc", ["H2", "H1", "H3", "H4"]),
        ("rating", ["H3", "H1", "H2", "H4"]),
    ],
)
def test_a_sort_orders_the_products(client: TestClient, sort: str, expected: list[str]) -> None:
    assert ids(search(client, QUERY, mode="keyword", sort=sort)) == expected


def test_the_number_of_ratings_and_the_id_decide_between_equal_products(
    client: TestClient,
) -> None:
    found = ids(search(client, "torque wrench", mode="keyword", sort="rating"))

    assert found == ["T4", "T3", "T2", "T1"]


def test_relevance_is_the_default(client: TestClient) -> None:
    assert search(client, QUERY, sort="relevance") == search(client, QUERY)


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid", "reranked"])
def test_sorted_pages_follow_each_other(client: TestClient, mode: str) -> None:
    whole = search(client, QUERY, mode=mode, sort="price_asc")
    pages = [
        ids(search(client, QUERY, mode=mode, sort="price_asc", limit=3, offset=offset))
        for offset in range(0, 15, 3)
    ]

    assert [product_id for page in pages for product_id in page] == ids(whole)
    prices = [float(item["price"]) for item in whole["items"]]
    assert prices == sorted(prices)
    # No model is needed for this order, so its absence degrades nothing.
    assert whole["degraded"] is False


def test_a_sort_of_few_products_leaves_none_out(client: TestClient) -> None:
    by_price = search(client, QUERY, sort="price_asc", brand_id=1)
    by_relevance = search(client, QUERY, brand_id=1)

    assert by_price["total"] == by_relevance["total"]
    assert by_price["sort_depth"] is by_relevance["sort_depth"] is None
    assert by_price["facets"] == by_relevance["facets"]


def test_when_sorting_takes_too_long_the_order_is_by_relevance(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, log: io.StringIO
) -> None:
    async def time_out(*_: object) -> list[str]:
        raise SearchTimeout("too slow")

    monkeypatch.setattr(hybrid, "sort_products", time_out)
    body = search(client, QUERY, sort="price_asc")

    assert body["degraded"] is True
    assert ids(body) == ids(search(client, QUERY))
    assert [w["message"] for w in warnings(log)] == ["sorting timed out"]


def test_an_unknown_sort_is_an_error(client: TestClient) -> None:
    response = client.get("/search", params={"q": QUERY, "sort": "newest"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


# Only the most relevant products are returned

# 100 products with the words in the title, and cheaper, better rated ones that only mention them.
STRONG = [f"S{n:03}" for n in range(100)]
WEAK = [f"W{n}" for n in range(5)]


@pytest.fixture(scope="module")
def deep_settings(
    create_database: CreateDatabase, tmp_path_factory: pytest.TempPathFactory
) -> Settings:
    products = (
        *(
            FixtureProduct(product_id, "Nitrile Gloves", price=f"{20 + n}.00")
            for n, product_id in enumerate(STRONG)
        ),
        *(
            FixtureProduct(
                product_id,
                "Hand Cream",
                "Soothes dry skin after a long day of work with nitrile gloves.",
                price="1.00",
                rating="5.0",
            )
            for product_id in WEAK
        ),
    )
    folder = write_catalog(tmp_path_factory.mktemp("sort") / "clean", products)
    settings = create_database("search_sort", folder)
    asyncio.run(embed(settings))
    return settings


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid", "reranked"])
@pytest.mark.parametrize("sort", ["price_asc", "rating"])
def test_a_sort_leaves_out_weak_matches_when_there_are_100_better_ones(
    deep_settings: Settings, mode: str, sort: str
) -> None:
    with running(deep_settings) as client:
        first = search(client, "nitrile gloves", mode=mode, sort=sort, limit=100)
        rest = search(client, "nitrile gloves", mode=mode, sort=sort, limit=100, offset=100)
        relevance = search(client, "nitrile gloves", mode=mode)

    assert sorted(ids(first)) == STRONG
    if sort == "price_asc":
        assert ids(first) == STRONG
    assert ids(rest) == []
    assert first["total"] == rest["total"] == first["sort_depth"] == 100
    assert (relevance["total"], relevance["sort_depth"]) == (105, None)
    # The facets still count the weak ones.
    assert first["facets"] == rest["facets"] == relevance["facets"]
    assert first["facets"]["ratings"][0]["count"] == 105


def test_the_number_of_sorted_products_is_a_setting(deep_settings: Settings) -> None:
    settings = deep_settings.model_copy(update={"search_sort_depth": 3})
    with running(settings) as client:
        by_relevance = ids(search(client, "nitrile gloves"))
        by_price = search(client, "nitrile gloves", sort="price_desc")

    assert ids(by_price) == sorted(by_relevance[:3], reverse=True)
    assert by_price["total"] == by_price["sort_depth"] == 3


@pytest.mark.parametrize(("depth", "expected"), [(104, 104), (105, None)])
def test_sort_depth_is_null_when_all_matches_fit(
    deep_settings: Settings, depth: int, expected: int | None
) -> None:
    settings = deep_settings.model_copy(update={"search_sort_depth": depth})
    with running(settings) as client:
        body = search(client, "nitrile gloves", sort="price_asc")

    assert (body["total"], body["sort_depth"]) == (depth, expected)


def test_when_sorting_takes_too_long_the_total_stays_the_same(
    deep_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def time_out(*_: object) -> list[str]:
        raise SearchTimeout("too slow")

    monkeypatch.setattr(hybrid, "sort_products", time_out)
    with running(deep_settings) as client:
        body = search(client, "nitrile gloves", sort="price_asc")

    assert (body["total"], body["sort_depth"], body["degraded"]) == (100, 100, True)


def test_the_best_products_are_those_of_the_model(catalog_settings: Settings) -> None:
    """With fewer sorted than reranked products, the model decides which ones are sorted."""
    settings = catalog_settings.model_copy(update={"search_sort_depth": 2})

    def cheapest_first(_query: str, features: Sequence[Sequence[float]]) -> list[float]:
        return [-row[FEATURES.index("log_price")] for row in features]

    with TestClient(create_app(settings, load_fake, lambda _: cheapest_first, None)) as client:
        best = ids(search(client, QUERY, mode="reranked"))
        dearest_first = ids(search(client, QUERY, mode="reranked", sort="price_desc"))
    with running(settings) as client:
        without_model = search(client, QUERY, mode="reranked", sort="price_desc")

    assert dearest_first == best[:2][::-1]
    assert without_model["degraded"] is True
