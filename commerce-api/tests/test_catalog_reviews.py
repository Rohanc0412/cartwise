"""GET /products/{id}/reviews against a real Postgres with the fixture data."""

from collections.abc import Callable
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

type Query = Callable[[str], list[asyncpg.Record]]

# Reviews that are equal in the main key come newest first.
SORT_KEYS = {
    "newest": "timestamp DESC, id DESC",
    "most_helpful": "helpful_votes DESC, timestamp DESC, id DESC",
    "highest": "rating DESC, timestamp DESC, id DESC",
    "lowest": "rating ASC, timestamp DESC, id DESC",
}


def walk(client: TestClient, **params: str | int) -> list[Any]:
    items: list[Any] = []
    for _ in range(100):
        response = client.get("/products/P01/reviews", params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        items += page["items"]
        if page["next_cursor"] is None:
            return items
        params["cursor"] = page["next_cursor"]
    raise AssertionError("the pages never end")


@pytest.mark.parametrize("limit", [1, 3, 20])
@pytest.mark.parametrize("sort", SORT_KEYS)
def test_pages_hold_every_review_once_in_order(
    client: TestClient, query: Query, sort: str, limit: int
) -> None:
    rows = query(f"SELECT id FROM reviews WHERE product_id = 'P01' ORDER BY {SORT_KEYS[sort]}")  # noqa: S608
    assert len(rows) == 20

    items = walk(client, sort=sort, limit=limit)

    assert [item["id"] for item in items] == [row["id"] for row in rows]


@pytest.mark.parametrize("sort", SORT_KEYS)
@pytest.mark.parametrize("rating", [1, 5])
def test_star_filter(client: TestClient, query: Query, sort: str, rating: int) -> None:
    rows = query(
        "SELECT id FROM reviews WHERE product_id = 'P01'"  # noqa: S608
        f" AND rating = {rating} ORDER BY {SORT_KEYS[sort]}"
    )

    items = walk(client, sort=sort, rating=rating, limit=3)

    assert [item["id"] for item in items] == [row["id"] for row in rows]
    assert {item["rating"] for item in items} == {rating}


def test_newest_is_the_default(client: TestClient) -> None:
    default = client.get("/products/P01/reviews").json()

    assert default == client.get("/products/P01/reviews", params={"sort": "newest"}).json()


def test_a_review(client: TestClient, query: Query) -> None:
    row = query("SELECT * FROM reviews WHERE product_id = 'D01' ORDER BY timestamp LIMIT 1")[0]

    item = client.get("/products/D01/reviews", params={"limit": 100}).json()["items"][-1]

    assert item == {
        "id": row["id"],
        "rating": row["rating"],
        "title": row["title"],
        "text": row["text"],
        "timestamp": row["timestamp"].isoformat().replace("+00:00", "Z"),
        "helpful_votes": row["helpful_votes"],
        "verified_purchase": row["verified_purchase"],
    }


def test_no_match_gives_an_empty_page(client: TestClient) -> None:
    response = client.get("/products/P03/reviews", params={"rating": 5})

    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


@pytest.mark.parametrize(
    ("name", "value"),
    [("rating", "0"), ("rating", "6"), ("limit", "101"), ("sort", "price_asc"), ("cursor", "x")],
)
def test_invalid_parameters(client: TestClient, name: str, value: str) -> None:
    response = client.get("/products/P01/reviews", params={name: value})

    assert response.status_code == 422
    assert name in response.json()["error"]["message"]
