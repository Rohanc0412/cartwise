"""Discontinued products, which stay in the database for their orders, are not found."""

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from search_api.settings import Settings
from search_catalog import CreateDatabase, embed, execute, ids, running, search, write_catalog


@pytest.fixture(scope="module")
def settings(create_database: CreateDatabase, tmp_path_factory: pytest.TempPathFactory) -> Settings:
    folder: Path = tmp_path_factory.mktemp("discontinued") / "clean"
    settings = create_database("discontinued_search", write_catalog(folder))
    asyncio.run(embed(settings))
    asyncio.run(
        execute(
            settings,
            "UPDATE products SET discontinued_at = now(), brand_id = NULL, category_id = NULL"
            " WHERE id IN ('H1', 'T4')",
        )
    )
    return settings


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with running(settings) as client:
        yield client


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
@pytest.mark.parametrize("filters", [{}, {"min_price": 1}])
def test_no_search_finds_them(client: TestClient, mode: str, filters: dict[str, int]) -> None:
    body = search(client, "wireless headset", mode=mode, **filters)

    found = ids(body)
    assert "H2" in found
    assert not {"H1", "T4"} & set(found)
    assert sum(item["count"] for item in body["facets"]["prices"]) == body["total"]


@pytest.mark.parametrize("q", ["torque", "torqe wrench"])
def test_autocomplete_suggests_the_next_product(client: TestClient, q: str) -> None:
    """By prefix and by similarity. Without T4, T3 has the most ratings."""
    assert [item["url"] for item in client.get("/autocomplete", params={"q": q}).json()] == [
        "/p/T3"
    ]
