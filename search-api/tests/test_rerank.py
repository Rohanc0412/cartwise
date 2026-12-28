"""mode=reranked of GET /search: the model reorders the first products of a hybrid search."""

import io
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import lightgbm
import numpy as np
import pytest
from cartwise_shared.ranking import FEATURES, MODEL_FILE, RANKER_FOLDER, RERANK_DEPTH
from fastapi.testclient import TestClient
from search_api.main import create_app
from search_api.search import hybrid
from search_api.search.products import SearchTimeout
from search_api.search.rerank import Ranker, load_ranker
from search_api.settings import Settings
from search_catalog import ids, load_fake, search, warnings

PRICE = FEATURES.index("log_price")


def cheapest_first(_query: str, features: Sequence[Sequence[float]]) -> list[float]:
    return [-row[PRICE] for row in features]


@contextmanager
def reranking(settings: Settings, ranker: Ranker | None) -> Iterator[TestClient]:
    with TestClient(create_app(settings, load_fake, lambda _: ranker, None)) as client:
        yield client


@pytest.fixture
def reranked(catalog_settings: Settings) -> Iterator[TestClient]:
    with reranking(catalog_settings, cheapest_first) as client:
        yield client


def save_model(models_dir: Path, names: Sequence[str] = FEATURES) -> None:
    """Train a tiny model that prefers a low price."""
    rng = np.random.default_rng(1)
    data = rng.random((400, len(names)))
    labels = (data[:, PRICE] < 0.5).astype(int)
    model = lightgbm.train(
        {"objective": "lambdarank", "verbosity": -1, "num_threads": 1},
        lightgbm.Dataset(data, labels, group=[20] * 20, feature_name=list(names)),
        5,
    )
    path = models_dir / RANKER_FOLDER / MODEL_FILE
    path.parent.mkdir(parents=True)
    path.write_text(model.model_to_string(), encoding="utf-8")


# The default mode


def test_a_request_without_a_mode_is_reranked(reranked: TestClient) -> None:
    response = reranked.get("/search", params={"q": "wireless headset"})

    body = response.raise_for_status().json()
    assert body == search(reranked, "wireless headset", mode="reranked")
    assert ids(body) != ids(search(reranked, "wireless headset", mode="hybrid"))
    assert body["degraded"] is False


def test_without_a_mode_and_a_model_the_answer_is_hybrid_and_degraded(
    catalog_settings: Settings,
) -> None:
    with reranking(catalog_settings, None) as client:
        body = client.get("/search", params={"q": "wireless headset"}).raise_for_status().json()
        expected = search(client, "wireless headset", mode="hybrid")

    assert body["degraded"] is True
    assert body["items"] == expected["items"]


# The order


def test_the_model_decides_the_order(reranked: TestClient) -> None:
    body = search(reranked, "wireless headset", mode="reranked", debug=True)

    prices = [float(item["price"]) for item in body["items"]]
    assert prices == sorted(prices)
    assert ids(body)[0] == "H4"
    assert body["degraded"] is False
    first = body["items"][0]["scores"]
    assert first["reranked"] < 0
    assert first["fused"] > 0
    assert first["semantic"]["rank"] >= 1


def test_equal_scores_keep_the_order_of_hybrid(catalog_settings: Settings) -> None:
    with reranking(catalog_settings, lambda _, features: [1.0] * len(features)) as client:
        assert ids(search(client, "zephyr fan", mode="reranked")) == ids(
            search(client, "zephyr fan")
        )


def test_products_after_the_first_ones_stay_where_they_are(
    reranked: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hybrid, "RERANK_DEPTH", 3)

    before = ids(search(reranked, "wireless headset"))
    after = ids(search(reranked, "wireless headset", mode="reranked"))

    assert after[3:] == before[3:]
    assert set(after[:3]) == set(before[:3])
    assert RERANK_DEPTH == 100


def test_pages_of_reranked_follow_each_other(reranked: TestClient) -> None:
    everything = ids(search(reranked, "wireless headset", mode="reranked"))
    pages = [
        ids(search(reranked, "wireless headset", mode="reranked", limit=3, offset=offset))
        for offset in range(0, 15, 3)
    ]

    assert [product_id for page in pages for product_id in page] == everything


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize(
    "filters", [{}, {"category_id": 1}, {"brand_id": 2, "min_price": "20"}, {"category_id": 99}]
)
def test_filters_and_facets_are_those_of_hybrid(
    reranked: TestClient, filters: dict[str, Any], cached: bool
) -> None:
    if cached:  # Then the facets of the second search come from the first one.
        search(reranked, "wireless headset", mode="reranked", **filters)
    body = search(reranked, "wireless headset", mode="reranked", **filters)
    expected = search(reranked, "wireless headset", **filters)

    assert set(ids(body)) == set(ids(expected))
    assert (body["total"], body["facets"]) == (expected["total"], expected["facets"])
    assert body["degraded"] is False


def test_a_query_without_results(reranked: TestClient) -> None:
    body = search(reranked, "-gaming", mode="reranked")

    assert (body["items"], body["total"], body["degraded"]) == ([], 0, False)


# Without a model


def test_without_a_model_the_answer_is_hybrid_and_degraded(
    catalog_settings: Settings, log: io.StringIO
) -> None:
    with reranking(catalog_settings, None) as client:
        first, second = (search(client, "wireless headset", mode="reranked") for _ in range(2))
        expected = search(client, "wireless headset")

    assert first["degraded"] is second["degraded"] is True
    assert first["items"] == expected["items"]
    assert first["facets"] == expected["facets"]
    assert expected["degraded"] is False
    assert [w["message"] for w in warnings(log)] == ["no ranking model, so hybrid order"] * 2


def test_when_the_product_facts_take_too_long_the_order_is_hybrid(
    reranked: TestClient, log: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def slow(*_: Any) -> None:  # noqa: ANN401
        raise SearchTimeout("too slow")

    monkeypatch.setattr(hybrid, "load_ranking_facts", slow)
    body = search(reranked, "wireless headset", mode="reranked")

    assert body["degraded"] is True
    assert ids(body) == ids(search(reranked, "wireless headset"))
    assert [w["message"] for w in warnings(log)] == ["reranking timed out"]


# Loading


def test_the_model_is_loaded_once_at_startup(catalog_settings: Settings, tmp_path: Path) -> None:
    save_model(tmp_path)
    loads: list[Path] = []

    def load(models_dir: Path) -> Ranker | None:
        loads.append(models_dir)
        return load_ranker(models_dir)

    settings = catalog_settings.model_copy(update={"models_dir": tmp_path})
    with TestClient(create_app(settings, load_fake, load)) as client:
        bodies = [search(client, "wireless headset", mode="reranked", debug=True) for _ in "ab"]

    assert loads == [tmp_path]
    assert bodies[0] == bodies[1]
    assert bodies[0]["degraded"] is False
    scores = [item["scores"]["reranked"] for item in bodies[0]["items"]]
    assert scores == sorted(scores, reverse=True)


def test_a_missing_model_is_logged(tmp_path: Path, log: io.StringIO) -> None:
    assert load_ranker(tmp_path) is None
    [warning] = warnings(log)
    assert warning["message"] == "ranking model not loaded"
    assert MODEL_FILE in warning["error"]


@pytest.mark.parametrize("broken", ["other features", "not a model", "empty"])
def test_an_unusable_model_counts_as_missing(tmp_path: Path, log: io.StringIO, broken: str) -> None:
    if broken == "other features":
        save_model(tmp_path, [*FEATURES[:-1], "something_else"])
    else:
        path = tmp_path / RANKER_FOLDER / MODEL_FILE
        path.parent.mkdir()
        path.write_text("" if broken == "empty" else "hello", encoding="utf-8")

    assert load_ranker(tmp_path) is None
    assert len(warnings(log)) == 1


def test_reranked_search_is_fast_on_a_small_catalog(reranked: TestClient) -> None:
    """Like the test of hybrid search; docs/results.md has the times on the real catalog."""
    search(reranked, "wireless headset", mode="reranked")
    times = sorted(
        float(
            reranked.get(
                "/search", params={"q": f"wireless headset {n}", "mode": "reranked"}
            ).headers["x-response-time-ms"]
        )
        for n in range(40)
    )

    assert times[37] < 200, times  # The 95th percentile.
