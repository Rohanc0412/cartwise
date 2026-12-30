"""The cart of a visitor, and what happens to it at sign-in."""

import asyncio
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from commerce_api.cart.store import CART_TTL_SECONDS, CartStore
from commerce_api.main import create_app
from commerce_api.sessions.cookie import COOKIE_NAME
from commerce_api.sessions.store import add_rotation_hook, hash_session_id
from commerce_api.settings import Settings
from container_fixtures import connect_async_redis, connect_postgres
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
    ('MASK', 'Mask', '', '[]', 0, 4.5, 10, now()),
    ('UNKNOWN_STOCK', 'Without inventory', '', '[]', 1, 4.5, 10, now());
INSERT INTO product_images (product_id, position, url) VALUES
    ('GLOVES', 1, 'https://example.test/second.jpg'),
    ('GLOVES', 0, 'https://example.test/first.jpg');
INSERT INTO inventory (product_id, available, reserved, version)
SELECT id, 0, 0, 0 FROM products WHERE id <> 'UNKNOWN_STOCK';
INSERT INTO shoppers (id) VALUES ('REVIEWER');
INSERT INTO sample_shoppers (position, shopper_id, display_name, top_categories)
VALUES (1, 'REVIEWER', 'Maya Torres', '{}');
"""
# Runs before every test, because the tests change stock and prices.
RESET = """
UPDATE inventory SET available = CASE product_id
    WHEN 'GLOVES' THEN 100 WHEN 'TAPE' THEN 4 ELSE 0 END;
UPDATE products SET price = CASE id WHEN 'GLOVES' THEN 19.99 ELSE 0.10 END;
"""

type Sql = Callable[[str], None]


@pytest.fixture(scope="session")
def cart_settings(
    new_database: Callable[[str], Settings], redis_address: dict[str, str | int]
) -> Settings:
    settings = new_database("cart").model_copy(update={**redis_address, "max_units_per_product": 5})
    _execute(settings, PRODUCTS)
    return settings


def _execute(settings: Settings, statements: str) -> None:
    url = settings.database_url.set(drivername="postgresql")

    async def run() -> None:
        connection = await connect_postgres(url.render_as_string(hide_password=False))
        try:
            await connection.execute(statements)
        finally:
            await connection.close()

    asyncio.run(run())


@pytest.fixture
def sql(cart_settings: Settings) -> Sql:
    _execute(cart_settings, RESET)
    return lambda statements: _execute(cart_settings, statements)


@pytest.fixture
def app(cart_settings: Settings, redis: Redis, sql: Sql) -> FastAPI:  # noqa: ARG001
    return create_app(cart_settings)


@pytest.fixture
def visitor(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def add(client: TestClient, product_id: str, quantity: int) -> Response:
    return client.post("/cart/items", json={"product_id": product_id, "quantity": quantity})


def update(client: TestClient, product_id: str, quantity: int) -> Response:
    return client.patch(f"/cart/items/{product_id}", json={"quantity": quantity})


def quantities(client: TestClient) -> dict[str, int]:
    response = client.get("/cart")
    assert response.status_code == 200
    return {item["product_id"]: item["quantity"] for item in response.json()["items"]}


def error_code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def session_id(client: TestClient) -> str:
    return client.cookies[COOKIE_NAME].split(".")[0]


def cart_key(session: str) -> str:
    return f"cart:{hash_session_id(session)}"


def sign_in(client: TestClient) -> Response:
    (shopper,) = client.get("/auth/sample-shoppers").json()["items"]
    return client.post("/auth/sign-in", json={"shopper_id": shopper["id"]})


def test_a_new_visitor_has_an_empty_cart(visitor: TestClient) -> None:
    response = visitor.get("/cart")

    assert response.status_code == 200
    assert response.json() == {"items": [], "sold_out_items": [], "subtotal": "0.00"}
    assert response.headers["cache-control"] == "no-store"
    assert COOKIE_NAME in visitor.cookies


def test_added_items_come_with_the_data_of_the_product(visitor: TestClient) -> None:
    added = add(visitor, "GLOVES", 2)
    add(visitor, "TAPE", 3)

    assert added.status_code == 200
    change = added.json()
    assert (change["product_id"], change["quantity"], change["message"]) == ("GLOVES", 2, None)
    assert [item["product_id"] for item in change["cart"]["items"]] == ["GLOVES"]
    assert visitor.get("/cart").json() == {
        "items": [
            {
                "product_id": "GLOVES",
                "title": "Gloves",
                "price": "19.99",
                "image_url": "https://example.test/first.jpg",
                "stock_status": "in_stock",
                "quantity": 2,
                "line_total": "39.98",
            },
            {
                "product_id": "TAPE",
                "title": "Tape",
                "price": "0.10",
                "image_url": None,
                "stock_status": "low_stock",
                "quantity": 3,
                "line_total": "0.30",
            },
        ],
        "sold_out_items": [],
        "subtotal": "40.28",
    }


def test_adding_a_product_again_adds_the_quantities(visitor: TestClient) -> None:
    add(visitor, "GLOVES", 2)

    assert add(visitor, "GLOVES", 3).json()["quantity"] == 5
    assert quantities(visitor) == {"GLOVES": 5}


def test_update_replaces_the_quantity(visitor: TestClient) -> None:
    add(visitor, "GLOVES", 5)

    change = update(visitor, "GLOVES", 2).json()

    assert (change["quantity"], change["message"]) == (2, None)
    assert change["cart"]["subtotal"] == "39.98"
    assert quantities(visitor) == {"GLOVES": 2}


def test_update_of_an_item_that_is_not_in_the_cart(visitor: TestClient) -> None:
    assert error_code(update(visitor, "GLOVES", 2)) == (404, "cart_item_not_found")
    assert quantities(visitor) == {}


def test_remove_can_be_repeated(visitor: TestClient) -> None:
    add(visitor, "GLOVES", 1)
    add(visitor, "TAPE", 1)

    for _ in range(2):
        response = visitor.delete("/cart/items/GLOVES")
        assert response.status_code == 200
        assert [item["product_id"] for item in response.json()["items"]] == ["TAPE"]


@pytest.mark.parametrize(("product_id", "limit"), [("GLOVES", 5), ("TAPE", 4)])
def test_quantities_are_capped_with_a_message(
    visitor: TestClient, product_id: str, limit: int
) -> None:
    exact = add(visitor, product_id, limit).json()
    assert (exact["quantity"], exact["message"]) == (limit, None)

    for response in (
        add(visitor, product_id, 1),
        update(visitor, product_id, limit + 1),
        add(visitor, product_id, 2**31 - 1),
    ):
        assert response.status_code == 200
        assert response.json()["quantity"] == limit
        assert str(limit) in response.json()["message"]
    assert quantities(visitor) == {product_id: limit}


def test_the_cap_comes_from_the_settings(cart_settings: Settings, redis: Redis, sql: Sql) -> None:  # noqa: ARG001
    settings = cart_settings.model_copy(update={"max_units_per_product": 7})
    with TestClient(create_app(settings)) as visitor:
        change = add(visitor, "GLOVES", 8).json()

    assert (change["quantity"], change["message"]) == (7, "You can have at most 7 of one product.")


async def test_simultaneous_adds_do_not_get_lost(redis: Redis, redis_url: str) -> None:  # noqa: ARG001
    clients = connect_async_redis(redis_url, decode_responses=True, connections=9)
    async with await clients as client:
        store = CartStore(client)
        await asyncio.gather(*(store.add("visitor", "GLOVES", 1, limit=8) for _ in range(9)))
        assert await store.read("visitor") == {"GLOVES": 8}


@pytest.mark.parametrize("product_id", ["MASK", "UNKNOWN_STOCK"])
def test_sold_out_products_cannot_be_added(visitor: TestClient, product_id: str) -> None:
    assert error_code(add(visitor, product_id, 1)) == (409, "sold_out")
    assert quantities(visitor) == {}


def test_an_item_that_sells_out_is_listed_apart_and_not_counted(
    visitor: TestClient, sql: Sql
) -> None:
    add(visitor, "GLOVES", 2)
    add(visitor, "TAPE", 3)
    sql("UPDATE inventory SET available = 0 WHERE product_id = 'GLOVES'")

    assert error_code(update(visitor, "GLOVES", 1)) == (409, "sold_out")
    cart = visitor.get("/cart").json()
    assert [item["product_id"] for item in cart["items"]] == ["TAPE"]
    (item,) = cart["sold_out_items"]
    assert (item["product_id"], item["quantity"]) == ("GLOVES", 2)
    assert (item["stock_status"], item["line_total"]) == ("sold_out", "39.98")
    assert cart["subtotal"] == "0.30"

    sql("UPDATE inventory SET available = 9 WHERE product_id = 'GLOVES'")
    cart = visitor.get("/cart").json()
    assert (len(cart["items"]), cart["sold_out_items"], cart["subtotal"]) == (2, [], "40.28")


def test_a_sold_out_item_can_be_removed(visitor: TestClient, sql: Sql) -> None:
    add(visitor, "GLOVES", 2)
    sql("UPDATE inventory SET available = 0")

    cart = visitor.delete("/cart/items/GLOVES").json()

    assert cart == {"items": [], "sold_out_items": [], "subtotal": "0.00"}


def test_unknown_products_and_invalid_quantities_are_refused(visitor: TestClient) -> None:
    assert error_code(add(visitor, "NOTHING", 1)) == (404, "product_not_found")
    assert error_code(add(visitor, "GLO\x00VES", 1)) == (422, "invalid_request")
    for quantity in (0, -1, 2**31):
        assert error_code(add(visitor, "GLOVES", quantity)) == (422, "invalid_request")
        assert error_code(update(visitor, "GLOVES", quantity)) == (422, "invalid_request")


def test_prices_are_read_at_request_time_and_never_stored(
    visitor: TestClient, redis: Redis, sql: Sql
) -> None:
    add(visitor, "GLOVES", 2)
    sql("UPDATE products SET price = 5.25")

    cart = visitor.get("/cart").json()

    assert (cart["items"][0]["price"], cart["subtotal"]) == ("5.25", "10.50")
    assert redis.hgetall(cart_key(session_id(visitor))) == {"GLOVES": "2"}


def test_a_product_that_left_the_catalog_is_not_shown(visitor: TestClient, redis: Redis) -> None:
    add(visitor, "GLOVES", 1)
    redis.hset(cart_key(session_id(visitor)), "GONE", "1")

    assert quantities(visitor) == {"GLOVES": 1}


def test_every_write_renews_the_7_days_and_reading_does_not(
    visitor: TestClient, redis: Redis
) -> None:
    add(visitor, "GLOVES", 2)
    add(visitor, "TAPE", 2)
    key = cart_key(session_id(visitor))
    assert CART_TTL_SECONDS == 604800

    writes: list[Callable[[], Any]] = [
        lambda: add(visitor, "GLOVES", 1),
        lambda: update(visitor, "GLOVES", 1),
        lambda: visitor.delete("/cart/items/GLOVES"),
    ]
    for write in writes:
        redis.expire(key, 100)
        visitor.get("/cart")
        assert 0 < redis.ttl(key) <= 100
        write()
        assert CART_TTL_SECONDS - 60 < redis.ttl(key) <= CART_TTL_SECONDS


def test_visitors_have_separate_carts(visitor: TestClient) -> None:
    add(visitor, "GLOVES", 1)
    first = visitor.cookies[COOKIE_NAME]

    visitor.cookies.clear()
    assert quantities(visitor) == {}
    add(visitor, "TAPE", 1)

    visitor.cookies.clear()
    visitor.cookies.set(COOKIE_NAME, first)
    assert quantities(visitor) == {"GLOVES": 1}


def test_the_cart_survives_sign_in(visitor: TestClient, redis: Redis) -> None:
    add(visitor, "GLOVES", 2)
    guest = session_id(visitor)

    assert sign_in(visitor).status_code == 200

    assert session_id(visitor) != guest
    assert quantities(visitor) == {"GLOVES": 2}
    assert not redis.exists(cart_key(guest))
    key = cart_key(session_id(visitor))
    assert CART_TTL_SECONDS - 60 < redis.ttl(key) <= CART_TTL_SECONDS
    # Session IDs give access, so Redis may hold only their hashes.
    pointers = [redis.get(key) for key in redis.keys("cart-moved:*")]
    stored = str([*redis.scan_iter(), *pointers])
    assert guest not in stored
    assert session_id(visitor) not in stored


def test_the_merge_adds_caps_and_can_run_twice(app: FastAPI, visitor: TestClient) -> None:
    async def merge(old_id: str, new_id: str) -> None:
        for hook in app.state.rotation_hooks:
            await hook(old_id, new_id)

    async def fill_and_merge() -> list[dict[str, int]]:
        store: CartStore = app.state.carts
        await store.add("guest", "GLOVES", 2, limit=5)  # In both carts
        await store.add("shopper", "GLOVES", 2, limit=5)
        await store.add("guest", "TAPE", 3, limit=5)  # In both, together over the stock of 4
        await store.add("shopper", "TAPE", 3, limit=5)
        await store.add("guest", "MASK", 3, limit=5)  # In both, sold out by now
        await store.add("shopper", "MASK", 3, limit=5)
        await store.add("guest", "GONE", 1, limit=5)  # Left the catalog
        results = []
        for _ in range(2):
            await merge("guest", "shopper")
            results.append(await store.read("shopper"))
        return results

    assert visitor.portal is not None
    first, second = visitor.portal.call(fill_and_merge)

    assert first == {"GLOVES": 4, "TAPE": 4, "MASK": 5}
    assert second == first


def test_the_merge_caps_at_the_limit_per_product(app: FastAPI, visitor: TestClient) -> None:
    async def fill_and_merge() -> dict[str, int]:
        store: CartStore = app.state.carts
        await store.add("guest", "GLOVES", 4, limit=5)
        await store.add("shopper", "GLOVES", 4, limit=5)
        await app.state.rotation_hooks[0]("guest", "shopper")
        return await store.read("shopper")

    assert visitor.portal is not None
    assert visitor.portal.call(fill_and_merge) == {"GLOVES": 5}


def test_a_sign_in_that_fails_after_the_merge_can_be_retried(
    app: FastAPI, visitor: TestClient, redis: Redis
) -> None:
    failures = 2

    async def later_hook(_old_id: str, _new_id: str) -> None:
        nonlocal failures
        if failures:
            failures -= 1
            raise RuntimeError("a later hook fails")

    add_rotation_hook(app, later_hook)
    add(visitor, "GLOVES", 2)
    guest = session_id(visitor)

    for tape in (1, 2):
        assert sign_in(visitor).status_code == 500
        # The visitor is still a guest and still has a cart that works.
        assert session_id(visitor) == guest
        assert add(visitor, "TAPE", 1).status_code == 200
        assert quantities(visitor) == {"GLOVES": 2, "TAPE": tape}

    assert sign_in(visitor).status_code == 200
    assert quantities(visitor) == {"GLOVES": 2, "TAPE": 2}
    assert redis.keys("cart:*") == [cart_key(session_id(visitor))]


async def test_a_write_that_arrives_during_the_sign_in_is_not_lost(
    redis: Redis,  # noqa: ARG001
    redis_url: str,
) -> None:
    async with await connect_async_redis(redis_url, decode_responses=True) as client:
        store = CartStore(client)
        await store.add("guest", "GLOVES", 1, limit=5)
        await store.merge("guest", "shopper", {"GLOVES": 5}, default_limit=5)
        await store.add("guest", "TAPE", 1, limit=5)

        assert await store.read("shopper") == {"GLOVES": 1, "TAPE": 1}
