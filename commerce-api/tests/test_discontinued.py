"""A discontinued product stays in the database, but shoppers cannot find or buy it."""

import asyncio
from collections.abc import Callable, Iterator

import pytest
from commerce_api.db import open_sessions
from commerce_api.inventory.holds import OutOfStockError, ShortItem, reserve
from commerce_api.main import create_app
from commerce_api.settings import Settings
from container_fixtures import connect_postgres
from fastapi.testclient import TestClient
from redis import Redis

SETUP = """
INSERT INTO categories VALUES (1, 'Safety', NULL, 'Safety');
INSERT INTO products
    (id, title, description, features, price, category_id, average_rating, rating_count, created_at)
VALUES
    ('GLOVES', 'Gloves', '', '[]', 1, 1, 4.5, 10, now()),
    ('TAPE', 'Tape', '', '[]', 1, 1, 4.5, 10, now());
INSERT INTO inventory (product_id, available, reserved, version)
SELECT id, 10, 0, 0 FROM products;
"""


@pytest.fixture(scope="module")
def settings(
    new_database: Callable[[str], Settings], redis_address: dict[str, str | int]
) -> Settings:
    settings = new_database("discontinued").model_copy(update=redis_address)
    execute(settings, SETUP)
    return settings


def execute(settings: Settings, statement: str) -> None:
    url = settings.database_url.set(drivername="postgresql")

    async def run() -> None:
        connection = await connect_postgres(url.render_as_string(hide_password=False))
        await connection.execute(statement)
        await connection.close()

    asyncio.run(run())


@pytest.fixture
def client(settings: Settings, redis: Redis) -> Iterator[TestClient]:  # noqa: ARG001
    execute(settings, "UPDATE products SET discontinued_at = NULL, category_id = 1")
    with TestClient(create_app(settings)) as client:
        for product_id in ("GLOVES", "TAPE"):
            added = client.post("/cart/items", json={"product_id": product_id, "quantity": 1})
            assert added.status_code == 200
        execute(
            settings,
            "UPDATE products SET discontinued_at = now(), category_id = NULL WHERE id = 'TAPE'",
        )
        yield client


def test_it_is_not_in_the_catalog(client: TestClient) -> None:
    assert [item["id"] for item in client.get("/products").json()["items"]] == ["GLOVES"]
    for path in ("/products/TAPE", "/products/TAPE/reviews"):
        response = client.get(path)
        assert (response.status_code, response.json()["error"]["code"]) == (
            404,
            "product_not_found",
        )
    assert client.get("/categories").json()["items"][0]["product_count"] == 1


def test_it_cannot_be_bought(client: TestClient) -> None:
    added = client.post("/cart/items", json={"product_id": "TAPE", "quantity": 1})
    assert added.status_code == 404

    cart = client.get("/cart").json()
    assert [item["product_id"] for item in cart["items"] + cart["sold_out_items"]] == ["GLOVES"]
    held = client.post("/checkout/holds").json()
    assert [item["product_id"] for item in held["items"]] == ["GLOVES"]


@pytest.mark.usefixtures("client")
async def test_a_load_right_before_the_holds_makes_it_short(settings: Settings) -> None:
    async with open_sessions(settings.database_url) as sessions:
        with pytest.raises(OutOfStockError) as error:
            async with sessions.begin() as session:
                await reserve(session, "visitor", {"GLOVES": 1, "TAPE": 1}, ttl_seconds=60)

    assert error.value.short_items == [ShortItem("TAPE", 1, 0)]
