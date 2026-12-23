"""GET /products and GET /categories against a real Postgres with the fixture data."""

from collections.abc import Callable
from typing import Any

import asyncpg
import pytest
from fastapi.testclient import TestClient

type Query = Callable[[str], list[asyncpg.Record]]

SORT_KEYS: dict[str, tuple[Callable[[asyncpg.Record], tuple[Any, ...]], bool]] = {
    "popularity": (lambda row: (row["rating_count"], row["id"]), True),
    "price_asc": (lambda row: (row["price"], row["id"]), False),
    "price_desc": (lambda row: (row["price"], row["id"]), True),
    "rating": (lambda row: (row["average_rating"], row["rating_count"], row["id"]), True),
}


def walk(client: TestClient, path: str, **params: str | int) -> list[Any]:
    """Follow next_cursor to the end and return all items."""
    items: list[Any] = []
    for _ in range(100):
        response = client.get(path, params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        items += page["items"]
        if page["next_cursor"] is None:
            return items
        assert len(page["items"]) == params["limit"]
        params["cursor"] = page["next_cursor"]
    raise AssertionError("the pages never end")


@pytest.mark.parametrize("limit", [1, 3, 100])
@pytest.mark.parametrize("sort", SORT_KEYS)
def test_pages_hold_every_product_once_in_order(
    client: TestClient, query: Query, sort: str, limit: int
) -> None:
    key, descending = SORT_KEYS[sort]
    rows = sorted(query("SELECT * FROM products"), key=key, reverse=descending)
    assert len(rows) > 15

    items = walk(client, "/products", sort=sort, limit=limit)

    assert [item["id"] for item in items] == [row["id"] for row in rows]


def test_a_new_product_neither_repeats_nor_hides_others(client: TestClient, query: Query) -> None:
    before = [item["id"] for item in walk(client, "/products", limit=100)]
    first = client.get("/products", params={"limit": 5}).json()
    query(
        "INSERT INTO products (id, title, description, features, price, average_rating,"
        " rating_count, created_at) VALUES ('NEW', 'New', '', '[]', 1, 5, 1000000, now())"
    )
    try:
        rest = walk(client, "/products", limit=5, cursor=first["next_cursor"])
    finally:
        query("DELETE FROM products WHERE id = 'NEW'")

    assert [item["id"] for item in first["items"] + rest] == before


def test_an_exactly_full_last_page_has_no_next_cursor(client: TestClient, query: Query) -> None:
    total = len(query("SELECT id FROM products"))

    page = client.get("/products", params={"limit": total}).json()

    assert len(page["items"]) == total
    assert page["next_cursor"] is None


@pytest.mark.parametrize(
    ("params", "condition"),
    [
        ({"brand_id": 1}, "brand_id = 1"),
        ({"min_price": "19.99"}, "price >= 19.99"),
        ({"max_price": "19.99"}, "price <= 19.99"),
        ({"min_price": "15", "max_price": "50"}, "price BETWEEN 15 AND 50"),
        ({"min_rating": "4.5"}, "average_rating >= 4.5"),
        ({"category_id": 3}, "category_id = 3"),
        (
            {"brand_id": 1, "category_id": 3, "min_price": "20", "min_rating": "4"},
            "brand_id = 1 AND category_id = 3 AND price >= 20 AND average_rating >= 4",
        ),
    ],
)
def test_filters(
    client: TestClient, query: Query, params: dict[str, str | int], condition: str
) -> None:
    expected = {row["id"] for row in query(f"SELECT id FROM products WHERE {condition}")}  # noqa: S608
    assert 0 < len(expected) < len(query("SELECT id FROM products"))

    items = walk(client, "/products", limit=2, sort="price_asc", **params)

    assert len(items) == len(expected)
    assert {item["id"] for item in items} == expected


def test_a_category_includes_its_subcategories(client: TestClient, query: Query) -> None:
    root = query("SELECT id FROM categories WHERE parent_id IS NULL")[0]["id"]
    assert not query(f"SELECT id FROM products WHERE category_id = {root}")  # noqa: S608
    expected = {row["id"] for row in query("SELECT id FROM products WHERE category_id IS NOT NULL")}

    items = walk(client, "/products", limit=4, category_id=root)

    assert {item["id"] for item in items} == expected
    assert len(items) == len(expected)


@pytest.mark.parametrize(
    "params", [{"category_id": 999}, {"brand_id": 999}, {"min_price": 9, "max_price": 1}]
)
def test_no_match_gives_an_empty_page(client: TestClient, params: dict[str, int]) -> None:
    response = client.get("/products", params=params)

    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


def test_a_listed_product(client: TestClient) -> None:
    items = {item["id"]: item for item in walk(client, "/products", limit=100)}

    assert items["D01"] == {
        "id": "D01",
        "title": "Pad's Best Grip",
        "price": "19.99",
        "brand": items["D02"]["brand"],
        "image_url": "https://example.test/a-big.jpg",
        "average_rating": 4.7,
        "rating_count": 321,
    }
    assert set(items["D01"]["brand"]) == {"id", "name"}
    assert items["D08"]["image_url"] is None
    assert items["D11"]["brand"] is None


def test_default_limit_and_sort(client: TestClient) -> None:
    parameters = client.get("/openapi.json").json()["paths"]["/products"]["get"]["parameters"]
    schemas = {item["name"]: item["schema"] for item in parameters}

    assert schemas["limit"]["default"] == 24
    assert schemas["sort"]["default"] == "popularity"
    assert (
        client.get("/products").json()
        == client.get("/products", params={"limit": 24, "sort": "popularity"}).json()
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("limit", "0"),
        ("limit", "101"),
        ("sort", "newest"),
        ("category_id", "x"),
        ("category_id", "2147483648"),
        ("brand_id", "2147483648"),
        ("min_price", "-1"),
        ("min_price", "NaN"),
        ("max_price", "1e-999999"),
        ("max_price", "123456789012"),
        ("min_rating", "5.1"),
        ("cursor", "nonsense"),
    ],
)
def test_invalid_parameters(client: TestClient, name: str, value: str) -> None:
    response = client.get("/products", params={name: value})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == ("invalid_cursor" if name == "cursor" else "invalid_request")
    assert name in error["message"]


def test_a_cursor_belongs_to_its_sort(client: TestClient) -> None:
    cursor = client.get("/products", params={"limit": 1, "sort": "price_asc"}).json()["next_cursor"]

    response = client.get("/products", params={"sort": "price_desc", "cursor": cursor})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_cursor"


def test_category_tree_with_counts(client: TestClient, query: Query) -> None:
    def flatten(nodes: list[Any], parent: int | None) -> list[tuple[int, str, int | None]]:
        return [
            entry
            for node in nodes
            for entry in (
                (node["id"], node["name"], parent),
                *flatten(node["children"], node["id"]),
            )
        ]

    def check_counts(nodes: list[Any]) -> None:
        for node in nodes:
            products = walk(client, "/products", limit=100, category_id=node["id"])
            assert node["product_count"] == len(products)
            check_counts(node["children"])

    response = client.get("/categories", params={"depth": 0})

    assert response.status_code == 200
    roots = response.json()["items"]
    expected = {tuple(row) for row in query("SELECT id, name, parent_id FROM categories")}
    assert set(flatten(roots, None)) == expected
    assert len(flatten(roots, None)) == len(expected)
    names = [node["name"] for node in roots[0]["children"]]
    assert names == sorted(names)
    assert roots[0]["product_count"] > 10
    check_counts(roots)
