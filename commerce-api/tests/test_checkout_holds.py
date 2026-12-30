"""POST /checkout/holds, and what a checkout in progress means for the cart and the sign-in."""

import asyncio
import re
import time
from collections.abc import Callable, Iterator
from typing import Any
from uuid import UUID

import pytest
from commerce_api.inventory.holds import confirm
from commerce_api.main import create_app
from commerce_api.sessions.cookie import COOKIE_NAME
from commerce_api.sessions.store import add_rotation_hook, hash_session_id
from commerce_api.settings import Settings
from container_fixtures import connect_postgres
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from redis import Redis

PRODUCTS = """
INSERT INTO products
    (id, title, description, features, price, average_rating, rating_count, created_at)
VALUES
    ('GLOVES', 'Gloves', '', '[]', 0, 4.5, 10, now()),
    ('TAPE', 'Tape', '', '[]', 0, 4.5, 10, now()),
    ('MASK', 'Mask', '', '[]', 0, 4.5, 10, now());
INSERT INTO inventory (product_id, available, reserved, version)
SELECT id, 0, 0, 0 FROM products;
INSERT INTO shoppers (id) VALUES ('REVIEWER');
INSERT INTO sample_shoppers (position, shopper_id, display_name, top_categories)
VALUES (1, 'REVIEWER', 'Maya Torres', '{}');
"""
# Runs before every test.
RESET = """
TRUNCATE checkouts CASCADE;
UPDATE inventory SET reserved = 0, available = CASE product_id
    WHEN 'GLOVES' THEN 100 WHEN 'TAPE' THEN 4 ELSE 3 END;
UPDATE products SET price = CASE id WHEN 'GLOVES' THEN 19.99 ELSE 0.10 END;
"""

type Sql = Callable[[str], list[tuple[Any, ...]]]


def _run(settings: Settings, statement: str) -> list[tuple[Any, ...]]:
    url = settings.database_url.set(drivername="postgresql")

    async def run() -> list[tuple[Any, ...]]:
        connection = await connect_postgres(url.render_as_string(hide_password=False))
        try:
            if statement.lstrip().startswith("SELECT"):
                return [tuple(row) for row in await connection.fetch(statement)]
            await connection.execute(statement)
            return []
        finally:
            await connection.close()

    return asyncio.run(run())


@pytest.fixture(scope="session")
def checkout_settings(
    new_database: Callable[[str], Settings], redis_address: dict[str, str | int]
) -> Settings:
    settings = new_database("checkout").model_copy(update=redis_address)
    _run(settings, PRODUCTS)
    return settings


@pytest.fixture
def sql(checkout_settings: Settings) -> Sql:
    _run(checkout_settings, RESET)
    return lambda statement: _run(checkout_settings, statement)


@pytest.fixture
def app(checkout_settings: Settings, redis: Redis, sql: Sql) -> FastAPI:  # noqa: ARG001
    return create_app(checkout_settings)


@pytest.fixture
def visitor(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def add(client: TestClient, product_id: str, quantity: int) -> Response:
    return client.post("/cart/items", json={"product_id": product_id, "quantity": quantity})


def update(client: TestClient, product_id: str, quantity: int) -> Response:
    return client.patch(f"/cart/items/{product_id}", json={"quantity": quantity})


def start(client: TestClient) -> Response:
    return client.post("/checkout/holds")


def started(client: TestClient) -> dict[str, Any]:
    response = start(client)
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def quantities(client: TestClient) -> dict[str, int]:
    return {item["product_id"]: item["quantity"] for item in client.get("/cart").json()["items"]}


def error_code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def session_id(client: TestClient) -> str:
    return client.cookies[COOKIE_NAME].split(".")[0]


def cart_key(client: TestClient) -> str:
    return f"cart:{hash_session_id(session_id(client))}"


def sign_in(client: TestClient) -> Response:
    (shopper,) = client.get("/auth/sample-shoppers").json()["items"]
    return client.post("/auth/sign-in", json={"shopper_id": shopper["id"]})


def complete(app: FastAPI, client: TestClient, checkout_id: str) -> bool:
    """Confirm the checkout for the current session, as an order does."""

    async def run() -> bool:
        async with app.state.sessions.begin() as session:
            return await confirm(session, UUID(checkout_id), session_id(client))

    assert client.portal is not None
    return client.portal.call(run)


def test_a_checkout_holds_the_cart(visitor: TestClient, sql: Sql) -> None:
    add(visitor, "GLOVES", 2)
    add(visitor, "TAPE", 3)

    response = start(visitor)

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert UUID(body.pop("checkout_id"))
    assert body.pop("expires_at")
    assert body == {
        "items": [
            {
                "product_id": "GLOVES",
                "title": "Gloves",
                "quantity": 2,
                "unit_price": "19.99",
                "line_total": "39.98",
            },
            {
                "product_id": "TAPE",
                "title": "Tape",
                "quantity": 3,
                "unit_price": "0.10",
                "line_total": "0.30",
            },
        ],
        "sold_out_items": [],
        "total": "40.28",
    }
    assert sql("SELECT product_id, available, reserved FROM inventory ORDER BY 1") == [
        ("GLOVES", 98, 2),
        ("MASK", 3, 0),
        ("TAPE", 1, 3),
    ]


def test_sold_out_items_are_skipped_and_reported(visitor: TestClient, sql: Sql) -> None:
    add(visitor, "GLOVES", 2)
    add(visitor, "MASK", 1)
    sql("UPDATE inventory SET available = 0 WHERE product_id = 'MASK'")

    body = started(visitor)

    assert [item["product_id"] for item in body["items"]] == ["GLOVES"]
    assert [item["product_id"] for item in body["sold_out_items"]] == ["MASK"]
    assert body["total"] == "39.98"


def test_a_cart_without_anything_to_buy(visitor: TestClient, sql: Sql) -> None:
    assert error_code(start(visitor)) == (409, "cart_empty")

    add(visitor, "MASK", 2)
    sql("UPDATE inventory SET available = 0")
    response = start(visitor)

    assert error_code(response) == (409, "out_of_stock")
    assert response.json()["error"]["short_items"] == [
        {"product_id": "MASK", "requested": 2, "available": 0}
    ]


def test_short_items_are_named_and_nothing_is_held(visitor: TestClient, sql: Sql) -> None:
    add(visitor, "GLOVES", 2)
    add(visitor, "TAPE", 3)
    sql("UPDATE inventory SET available = 1 WHERE product_id = 'TAPE'")

    response = start(visitor)

    assert error_code(response) == (409, "out_of_stock")
    assert response.json()["error"]["short_items"] == [
        {"product_id": "TAPE", "requested": 3, "available": 1}
    ]
    assert sql("SELECT sum(reserved) FROM inventory") == [(0,)]


def test_the_limit_per_product_is_checked_again(
    visitor: TestClient, redis: Redis, sql: Sql
) -> None:
    add(visitor, "GLOVES", 5)
    redis.hset(cart_key(visitor), "GLOVES", "6")  # Saved when the limit was higher

    assert error_code(start(visitor)) == (422, "quantity_limit")
    assert sql("SELECT count(*) FROM checkouts") == [(0,)]


def test_a_new_checkout_replaces_the_old_one(app: FastAPI, visitor: TestClient, sql: Sql) -> None:
    add(visitor, "MASK", 3)
    first = started(visitor)["checkout_id"]

    # All units are held by this visitor, so they are free for the same visitor.
    second = started(visitor)["checkout_id"]

    assert second != first
    assert sql("SELECT available, reserved FROM inventory WHERE product_id = 'MASK'") == [(0, 3)]
    assert not complete(app, visitor, first)
    assert complete(app, visitor, second)


def test_the_held_price_survives_a_change_of_the_catalog(visitor: TestClient, sql: Sql) -> None:
    add(visitor, "GLOVES", 1)
    started(visitor)
    sql("UPDATE products SET price = 50")

    assert sql("SELECT unit_price::text FROM holds") == [("19.99",)]
    assert started(visitor)["total"] == "50.00"


def test_own_held_units_count_as_available_in_the_cart(visitor: TestClient, app: FastAPI) -> None:
    add(visitor, "MASK", 3)
    started(visitor)

    assert quantities(visitor) == {"MASK": 3}  # Not in sold_out_items
    assert update(visitor, "MASK", 2).json()["quantity"] == 2
    raised = update(visitor, "MASK", 4).json()
    assert raised["quantity"] == 3
    assert raised["message"] == "Only 3 are available, so your cart has 3."

    with TestClient(app) as other:
        assert error_code(add(other, "MASK", 1)) == (409, "sold_out")


def test_a_guest_who_signs_in_can_complete_the_checkout(
    app: FastAPI, visitor: TestClient, sql: Sql
) -> None:
    add(visitor, "MASK", 3)
    add(visitor, "TAPE", 3)
    checkout_id = started(visitor)["checkout_id"]
    guest = session_id(visitor)

    assert sign_in(visitor).status_code == 200

    # Of TAPE 1 unit is left, of MASK none; without the own holds the cart would shrink.
    assert quantities(visitor) == {"MASK": 3, "TAPE": 3}
    assert session_id(visitor) != guest
    assert guest not in str(sql("SELECT * FROM checkouts"))
    assert complete(app, visitor, checkout_id)
    assert sql("SELECT product_id, available, reserved FROM inventory ORDER BY 1") == [
        ("GLOVES", 100, 0),
        ("MASK", 0, 0),
        ("TAPE", 1, 0),
    ]


def test_a_sign_in_that_fails_after_the_hooks_keeps_the_checkout(
    app: FastAPI, visitor: TestClient
) -> None:
    failures = 1

    async def later_hook(_old_id: str, _new_id: str) -> None:
        nonlocal failures
        if failures:
            failures -= 1
            raise RuntimeError("a later hook fails")

    add_rotation_hook(app, later_hook)
    add(visitor, "MASK", 3)
    checkout_id = started(visitor)["checkout_id"]

    assert sign_in(visitor).status_code == 500
    assert quantities(visitor) == {"MASK": 3}
    assert sign_in(visitor).status_code == 200
    assert quantities(visitor) == {"MASK": 3}
    assert complete(app, visitor, checkout_id)


def test_starting_checkouts_is_limited_per_session(
    checkout_settings: Settings,
    redis: Redis,
    sql: Sql,  # noqa: ARG001
) -> None:
    settings = checkout_settings.model_copy(update={"checkout_holds_per_minute": 2})
    with TestClient(create_app(settings)) as visitor:
        add(visitor, "GLOVES", 1)
        assert [start(visitor).status_code for _ in range(2)] == [201, 201]

        refused = start(visitor)
        assert error_code(refused) == (429, "rate_limited")
        assert re.fullmatch(r"[1-9]\d?", refused.headers["retry-after"])
        assert session_id(visitor) not in str(redis.keys("*"))

        first = visitor.cookies[COOKIE_NAME]
        visitor.cookies.clear()
        add(visitor, "GLOVES", 1)
        assert start(visitor).status_code == 201  # Another session

        visitor.cookies.clear()
        visitor.cookies.set(COOKIE_NAME, first)
        (key,) = redis.keys(f"rate:checkout-holds:{hash_session_id(session_id(visitor))}")
        redis.delete(key)  # The minute is over.
        assert start(visitor).status_code == 201


def test_a_long_wait_for_a_product_is_answered_with_503(
    checkout_settings: Settings, visitor: TestClient
) -> None:
    add(visitor, "GLOVES", 1)
    url = checkout_settings.database_url.set(drivername="postgresql")

    async def start_while_locked() -> Response:
        connection = await connect_postgres(url.render_as_string(hide_password=False))
        try:
            async with connection.transaction():
                await connection.execute("SELECT FROM inventory FOR UPDATE")
                return await asyncio.to_thread(start, visitor)
        finally:
            await connection.close()

    response = asyncio.run(start_while_locked())

    assert error_code(response) == (503, "checkout_busy")
    assert response.headers["retry-after"] == "1"
    assert start(visitor).status_code == 201


def test_the_app_releases_expired_holds(
    checkout_settings: Settings,
    redis: Redis,  # noqa: ARG001
    sql: Sql,
) -> None:
    settings = checkout_settings.model_copy(update={"hold_ttl": 1, "hold_sweep_seconds": 0.2})
    with TestClient(create_app(settings)) as visitor:
        add(visitor, "MASK", 3)
        started(visitor)
        assert sql("SELECT sum(reserved) FROM inventory") == [(3,)]

        deadline = time.monotonic() + 10
        while sql("SELECT status FROM checkouts") != [("expired",)]:
            assert time.monotonic() < deadline, "the holds did not expire"
            time.sleep(0.1)

    assert sql("SELECT sum(reserved) FROM inventory") == [(0,)]
    assert sql("SELECT available FROM inventory WHERE product_id = 'MASK'") == [(3,)]


def test_the_app_uses_the_naive_mode_when_it_is_set(
    checkout_settings: Settings,
    redis: Redis,  # noqa: ARG001
    sql: Sql,
) -> None:
    settings = checkout_settings.model_copy(update={"inventory_mode": "naive"})
    with TestClient(create_app(settings)) as visitor:
        add(visitor, "MASK", 3)
        started(visitor)
        started(visitor)

    assert sql("SELECT available, reserved FROM inventory WHERE product_id = 'MASK'") == [(0, 3)]
