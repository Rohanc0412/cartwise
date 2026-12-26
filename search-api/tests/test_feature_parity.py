"""Training and search-api must compute identical features, each on its own way to the data."""

from collections.abc import Sequence

import pytest
from cartwise_pipelines.search_ranking.build_dataset import collect
from cartwise_shared.ranking import FEATURES
from search_api.settings import Settings
from search_catalog import connect, load_fake

from evals.search.dataset import Query
from evals.search.run import open_search

TEXTS = (
    "wireless headset",
    "zephyr fan",  # A brand.
    "earphones",  # Not in keyword search.
    "headset -gaming",  # The model of the embeddings and the features do not see "gaming".
    '"torque wrench" or gloves',
    "a stand for my headset under $25",
)


@pytest.fixture
def seen() -> dict[str, list[list[float]]]:
    return {}


async def test_feature_parity_of_training_and_serving(
    catalog_settings: Settings, seen: dict[str, list[list[float]]]
) -> None:
    queries = [
        Query(id=f"head-{n:02}", type="head", query=text, note="For the parity test")
        for n, text in enumerate(TEXTS, start=1)
    ]

    def record(query: str, features: Sequence[Sequence[float]]) -> list[float]:
        seen[query] = [list(row) for row in features]
        return [0.0] * len(features)

    connection = await connect(catalog_settings)
    try:
        async with open_search(catalog_settings, load_fake, load_ranker=lambda _: record) as client:
            groups = await collect(client, connection, queries)
            for query in queries:
                params: dict[str, str] = {"q": query.query, "mode": "reranked"}
                body = (await client.get("/search", params=params)).raise_for_status().json()
                assert body["degraded"] is False
    finally:
        await connection.close()

    assert [group.query.query for group in groups] == list(TEXTS)
    for group in groups:
        assert group.features, group.query
        assert all(len(row) == len(FEATURES) for row in group.features)
        assert group.features == seen[group.query.query]  # Exactly, not only nearly.
    # The pairs are not trivial: every feature that these queries can change does change.
    rows = [row for group in groups for row in group.features]
    constant = {name for i, name in enumerate(FEATURES) if len({row[i] for row in rows}) == 1}
    assert constant <= {"in_semantic"}
