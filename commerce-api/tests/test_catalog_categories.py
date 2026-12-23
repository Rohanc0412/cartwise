"""GET /categories: how much of the tree it returns, and caching.

The fixture tree is Video Games > PC > (Games, Accessories) and Video Games > Xbox.
"""

from collections.abc import Callable
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

type Query = Callable[[str], list[asyncpg.Record]]


def names(nodes: list[Any]) -> dict[str, Any]:
    return {node["name"]: names(node["children"]) for node in nodes}


@pytest.fixture
def ids(query: Query) -> dict[str, int]:
    return {row["name"]: row["id"] for row in query("SELECT id, name FROM categories")}


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, {"Video Games": {"PC": {}, "Xbox": {}}}),
        ({"depth": 1}, {"Video Games": {}}),
        ({"depth": 2}, {"Video Games": {"PC": {}, "Xbox": {}}}),
        ({"depth": 3}, {"Video Games": {"PC": {"Accessories": {}, "Games": {}}, "Xbox": {}}}),
        ({"depth": 0}, {"Video Games": {"PC": {"Accessories": {}, "Games": {}}, "Xbox": {}}}),
    ],
)
def test_depth(client: TestClient, params: dict[str, int], expected: dict[str, Any]) -> None:
    assert names(client.get("/categories", params=params).json()["items"]) == expected


def test_a_cut_branch_keeps_its_count_and_says_there_is_more(client: TestClient) -> None:
    full = client.get("/categories", params={"depth": 0}).json()["items"][0]
    cut = client.get("/categories", params={"depth": 1}).json()["items"][0]

    assert cut == full | {"children": []}
    assert cut["has_children"] is True
    xbox = next(node for node in full["children"] if node["name"] == "Xbox")
    assert xbox["has_children"] is False


def test_parent_id_returns_the_categories_below_it(client: TestClient, ids: dict[str, int]) -> None:
    def below(name: str, **params: int) -> dict[str, Any]:
        response = client.get("/categories", params={"parent_id": ids[name], **params})
        assert response.status_code == 200
        return names(response.json()["items"])

    assert below("Video Games") == {"PC": {"Accessories": {}, "Games": {}}, "Xbox": {}}
    assert below("Video Games", depth=1) == {"PC": {}, "Xbox": {}}
    assert below("PC") == {"Accessories": {}, "Games": {}}
    assert below("Games") == {}


def test_unknown_parent(client: TestClient) -> None:
    response = client.get("/categories", params={"parent_id": 999})

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "category_not_found", "message": "No category has the id 999"}
    }


@pytest.mark.parametrize("params", [{"depth": -1}, {"parent_id": 0}, {"parent_id": 2**31}])
def test_invalid_parameters(client: TestClient, params: dict[str, int]) -> None:
    assert client.get("/categories", params=params).status_code == 422


def test_an_unchanged_tree_is_not_sent_again(client: TestClient) -> None:
    first = client.get("/categories")
    etag = first.headers["etag"]
    assert first.headers["cache-control"] == "public, max-age=300"

    for header in (etag, f"W/{etag}", f'"other", {etag}', "*"):
        again = client.get("/categories", headers={"If-None-Match": header})
        assert again.status_code == 304
        assert again.content == b""
        assert again.headers["etag"] == etag
        assert again.headers["cache-control"] == "public, max-age=300"


def test_a_changed_tree_is_sent(client: TestClient, query: Query, ids: dict[str, int]) -> None:
    etag = client.get("/categories").headers["etag"]
    query(f"UPDATE categories SET name = 'Xbox One' WHERE id = {ids['Xbox']}")  # noqa: S608
    try:
        changed = client.get("/categories", headers={"If-None-Match": etag})
    finally:
        query(f"UPDATE categories SET name = 'Xbox' WHERE id = {ids['Xbox']}")  # noqa: S608

    assert changed.status_code == 200
    assert changed.headers["etag"] != etag
    assert client.get("/categories", params={"depth": 1}).headers["etag"] != etag
