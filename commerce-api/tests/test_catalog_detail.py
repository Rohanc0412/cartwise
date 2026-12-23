"""GET /products/{id} against a real Postgres with the fixture data."""

from collections.abc import Callable

import asyncpg
import pytest
from fastapi.testclient import TestClient

type Query = Callable[[str], list[asyncpg.Record]]


def test_full_detail(client: TestClient, query: Query) -> None:
    category = {row["name"]: row["id"] for row in query("SELECT id, name FROM categories")}
    brand = query(
        "SELECT b.id, b.name FROM brands b JOIN products p ON b.id = brand_id WHERE p.id = 'D01'"
    )[0]
    reviews = query("SELECT rating FROM reviews WHERE product_id = 'D01'")

    response = client.get("/products/D01")

    assert response.status_code == 200
    assert response.json() == {
        "id": "D01",
        "title": "Pad's Best Grip",
        "description": "Line one\nLine & two\n\nSecond\npart",
        "features": ["Fast", "Costs < 5 & > 3"],
        "price": "19.99",
        "brand": {"id": brand["id"], "name": brand["name"]},
        "category_path": [
            {"id": category[name], "name": name} for name in ("Video Games", "PC", "Games")
        ],
        "images": ["https://example.test/a-big.jpg", "https://example.test/b.jpg"],
        "rating_summary": {
            "average": 4.7,
            "rating_count": 321,
            "review_count": len(reviews),
            "stars": {
                str(star): sum(row["rating"] == star for row in reviews) for star in range(1, 6)
            },
        },
        "stock_status": "in_stock",
    }


def test_star_counts_cover_all_reviews(client: TestClient) -> None:
    summary = client.get("/products/P01").json()["rating_summary"]

    assert summary["stars"] == {"1": 4, "2": 4, "3": 4, "4": 4, "5": 4}
    assert summary["review_count"] == 20


def test_stars_without_reviews_are_zero(client: TestClient) -> None:
    summary = client.get("/products/P03").json()["rating_summary"]

    assert summary["stars"] == {"1": 1, "2": 0, "3": 0, "4": 0, "5": 0}


def test_missing_parts_are_empty(client: TestClient) -> None:
    assert client.get("/products/D08").json()["images"] == []
    assert client.get("/products/D09").json()["category_path"] == []
    assert client.get("/products/D11").json()["brand"] is None


@pytest.mark.parametrize(
    ("product_id", "status"),
    [
        ("P01", "in_stock"),  # 5 available
        ("P02", "low_stock"),  # 4
        ("P03", "low_stock"),  # 1
        ("P04", "sold_out"),  # 0
        ("P05", "sold_out"),  # no inventory row
    ],
)
def test_stock_status(client: TestClient, product_id: str, status: str) -> None:
    assert client.get(f"/products/{product_id}").json()["stock_status"] == status


@pytest.mark.parametrize("path", ["/products/NOPE", "/products/NOPE/reviews"])
def test_unknown_product(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "product_not_found", "message": "No product has the id 'NOPE'"}
    }


@pytest.mark.parametrize("path", ["/products/a%00b", "/products/a%00b/reviews"])
def test_an_id_that_postgres_cannot_store(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
