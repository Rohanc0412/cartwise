"""POST /checkout creates exactly one order per idempotency key, whatever the client does."""

import asyncio
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import asyncpg
import pytest
from commerce_api.main import create_app
from commerce_api.orders import service
from commerce_api.orders.retry import retry_payments
from commerce_api.payments.provider import PaymentError, PaymentRefusedError
from commerce_api.payments.simulated import SimulatedProvider
from commerce_api.sessions.cookie import COOKIE_NAME
from commerce_api.settings import Settings
from container_fixtures import connect_postgres
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from scripts.invariants import find_violations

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
TRUNCATE checkouts, outbox_events, stock_adjustments CASCADE;
UPDATE inventory SET reserved = 0, available = 10;
INSERT INTO stock_adjustments (product_id, delta, reason) SELECT id, 10, 'test' FROM products;
UPDATE products SET title = initcap(id), price = CASE id WHEN 'GLOVES' THEN 19.99 ELSE 0.10 END;
DELETE FROM product_images;
INSERT INTO product_images (product_id, position, url) VALUES
    ('GLOVES', 2, 'https://example.test/second.jpg'),
    ('GLOVES', 1, 'https://example.test/first.jpg');
"""
ADDRESS = {
    "name": "Maya Torres",
    "line1": "1 Main Street",
    "city": "Springfield",
    "postal_code": "12345",
    "country": "US",
}
EMAIL = "maya@example.com"
ABANDON = "UPDATE idempotency_keys SET lease_expires_at = now() WHERE status = 'in_progress'"
EXPIRE = "UPDATE checkouts SET expires_at = now()"
DUE = "UPDATE payments SET next_attempt_at = now() WHERE next_attempt_at IS NOT NULL"

type Sql = Callable[[str], list[tuple[Any, ...]]]


class RecordingProvider(SimulatedProvider):
    """Remembers the calls; the tests set what fails, and what happens during an authorization."""

    def __init__(self) -> None:
        super().__init__()
        self.authorized: list[UUID] = []
        self.captured: list[UUID] = []
        self.voided: list[UUID] = []
        self.capture_error: Exception | None = None
        self.authorize_error: Exception | None = None
        self.meanwhile: Callable[[], None] | None = None

    async def authorize(self, payment_id: UUID, amount: Decimal, token: str) -> str:
        reference = await super().authorize(payment_id, amount, token)
        self.authorized.append(payment_id)
        if self.meanwhile:
            await asyncio.to_thread(self.meanwhile)
        if self.authorize_error:
            raise self.authorize_error
        return reference

    async def capture(self, payment_id: UUID, reference: str) -> None:
        await super().capture(payment_id, reference)
        if self.capture_error:
            raise self.capture_error
        self.captured.append(payment_id)

    async def void(self, payment_id: UUID, amount: Decimal, reference: str | None) -> None:
        await super().void(payment_id, amount, reference)
        self.voided.append(payment_id)


def _run(settings: Settings, use: Callable[[asyncpg.Connection], Any]) -> Any:  # noqa: ANN401
    url = settings.database_url.set(drivername="postgresql")

    async def run() -> Any:  # noqa: ANN401
        connection = await connect_postgres(url.render_as_string(hide_password=False))
        try:
            return await use(connection)
        finally:
            await connection.close()

    return asyncio.run(run())


@pytest.fixture(scope="session")
def order_settings(
    new_database: Callable[[str], Settings], redis_address: dict[str, str | int]
) -> Settings:
    settings = new_database("orders").model_copy(
        # Only the tests run the background jobs, and they start many checkouts.
        update={
            **redis_address,
            "payment_retry_seconds": 3600,
            "hold_sweep_seconds": 3600,
            "checkout_holds_per_minute": 1000,
        }
    )
    _run(settings, lambda connection: connection.execute(PRODUCTS))
    return settings


@pytest.fixture
def sql(order_settings: Settings) -> Sql:
    def run(statement: str) -> list[tuple[Any, ...]]:
        if statement.lstrip().startswith("SELECT"):
            rows = _run(order_settings, lambda connection: connection.fetch(statement))
            return [tuple(row) for row in rows]
        _run(order_settings, lambda connection: connection.execute(statement))
        return []

    run(RESET)
    return run


@pytest.fixture
def app(order_settings: Settings, redis: Redis, sql: Sql) -> FastAPI:  # noqa: ARG001
    return create_app(order_settings)


@pytest.fixture
def provider() -> RecordingProvider:
    return RecordingProvider()


@pytest.fixture
def visitor(app: FastAPI, provider: RecordingProvider) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as client:
        app.state.payments = provider
        yield client


def hold(client: TestClient, **quantities: int) -> str:
    for product_id, quantity in (quantities or {"GLOVES": 2, "TAPE": 1}).items():
        client.post("/cart/items", json={"product_id": product_id, "quantity": quantity})
    response = client.post("/checkout/holds")
    assert response.status_code == 201, response.text
    checkout_id: str = response.json()["checkout_id"]
    return checkout_id


def add(client: TestClient, product_id: str, quantity: int) -> None:
    item = {"product_id": product_id, "quantity": quantity}
    assert client.post("/cart/items", json=item).status_code == 200


def cart(client: TestClient) -> dict[str, int]:
    content = client.get("/cart").json()
    items = content["items"] + content["sold_out_items"]
    return {item["product_id"]: item["quantity"] for item in items}


def body(checkout_id: str, token: str = "card", **address: str) -> dict[str, Any]:  # noqa: S107
    return {
        "checkout_id": checkout_id,
        "payment_token": token,
        "email": EMAIL,
        "shipping_address": ADDRESS | address,
    }


def pay(client: TestClient, order: dict[str, Any], key: str = "key") -> Response:
    return client.post("/checkout", json=order, headers={"Idempotency-Key": key})


def error_code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def retry(app: FastAPI, client: TestClient) -> None:
    async def run() -> None:
        await retry_payments(app.state.sessions, app.state.payments)

    assert client.portal is not None
    client.portal.call(run)


def stock(sql: Sql) -> dict[str, tuple[int, int]]:
    rows = sql("SELECT product_id, available, reserved FROM inventory WHERE product_id <> 'MASK'")
    return {product_id: (available, reserved) for product_id, available, reserved in rows}


FULL = {"GLOVES": (10, 0), "TAPE": (10, 0)}


def assert_no_order(sql: Sql) -> None:
    assert sql("SELECT count(*) FROM orders") == [(0,)]
    assert sql("SELECT count(*) FROM outbox_events") == [(0,)]


def test_an_order_is_created_and_paid(
    visitor: TestClient, provider: RecordingProvider, sql: Sql, order_settings: Settings
) -> None:
    checkout_id = hold(visitor)

    response = pay(visitor, body(checkout_id))

    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    assert "idempotency-replayed" not in response.headers
    order = response.json()
    assert UUID(order.pop("order_id"))
    assert order.pop("created_at")
    assert order == {
        "checkout_id": checkout_id,
        "status": "placed",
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
                "quantity": 1,
                "unit_price": "0.10",
                "line_total": "0.10",
            },
        ],
        "total": "40.08",
    }
    assert stock(sql) == {"GLOVES": (8, 0), "TAPE": (9, 0)}
    assert sql("SELECT status, amount::text FROM payments") == [("captured", "40.08")]
    assert provider.captured == provider.authorized
    assert sql("SELECT type, payload->>'total', published_at FROM outbox_events") == [
        ("order.placed", "40.08", None)
    ]
    assert sql("SELECT shipping_address->>'city', email, shopper_id FROM orders") == [
        ("Springfield", EMAIL, None)
    ]
    # The email stays in the order: the consumers of the events do not need it.
    assert EMAIL not in response.text
    assert EMAIL not in str(sql("SELECT payload FROM outbox_events"))
    assert _run(order_settings, find_violations) == []


def test_the_order_uses_the_prices_of_the_holds(visitor: TestClient, sql: Sql) -> None:
    checkout_id = hold(visitor, GLOVES=1)
    sql("UPDATE products SET price = 500")

    assert pay(visitor, body(checkout_id)).json()["total"] == "19.99"
    assert sql("SELECT amount::text FROM payments") == [("19.99",)]


def test_nothing_from_the_cookie_is_stored(visitor: TestClient, sql: Sql) -> None:
    pay(visitor, body(hold(visitor)))

    session_id = visitor.cookies[COOKIE_NAME].split(".")[0]
    for table in ("orders", "idempotency_keys", "payments", "outbox_events", "checkouts"):
        rows = sql(f"SELECT * FROM {table}")  # noqa: S608
        assert rows
        assert session_id not in str(rows)


def test_concurrent_identical_requests_create_one_order(
    visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    """While the first request works, the others get 409, so a client asks again."""
    order = body(hold(visitor))
    provider.meanwhile = lambda: time.sleep(0.3)
    in_progress = 0

    def pay_until_answered(_: int) -> Response:
        nonlocal in_progress
        deadline = time.monotonic() + 30
        while True:
            response = pay(visitor, order)
            if response.status_code != 409:
                return response
            assert error_code(response) == (409, "checkout_in_progress")
            assert response.headers["retry-after"] == "1"
            in_progress += 1
            assert time.monotonic() < deadline
            time.sleep(0.05)

    with ThreadPoolExecutor(20) as threads:
        responses = list(threads.map(pay_until_answered, range(20)))

    assert in_progress > 0
    assert [response.status_code for response in responses] == [201] * 20
    assert len({response.content for response in responses}) == 1
    replayed = [response.headers.get("idempotency-replayed") for response in responses]
    assert sorted(replayed, key=str) == [None] + ["true"] * 19
    assert sql("SELECT count(*) FROM orders") == [(1,)]
    assert sql("SELECT count(*) FROM outbox_events") == [(1,)]
    assert len(provider.authorized) == len(provider.captured) == 1
    assert stock(sql) == {"GLOVES": (8, 0), "TAPE": (9, 0)}


def test_concurrent_requests_with_different_keys_create_one_order(
    app: FastAPI, visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    order = body(hold(visitor))

    with ThreadPoolExecutor(10) as threads:
        responses = list(threads.map(lambda n: pay(visitor, order, f"key-{n}"), range(10)))

    assert sorted(response.status_code for response in responses) == [201] + [409] * 9
    assert sql("SELECT count(*) FROM orders") == [(1,)]
    retry(app, visitor)
    # Every authorization was either captured for the order or given back.
    assert len(provider.captured) == 1
    assert set(provider.authorized) == {*provider.captured, *provider.voided}


def test_the_key_is_required(visitor: TestClient, sql: Sql) -> None:
    order = body(hold(visitor))

    for headers in ({}, {"Idempotency-Key": " "}):
        response = visitor.post("/checkout", json=order, headers=headers)
        assert error_code(response) == (400, "idempotency_key_missing")
    assert error_code(pay(visitor, order, "k" * 256)) == (422, "invalid_request")
    assert sql("SELECT count(*) FROM idempotency_keys") == [(0,)]


def test_an_invalid_body_does_not_use_up_the_key(visitor: TestClient) -> None:
    checkout_id = hold(visitor)

    assert error_code(pay(visitor, body(checkout_id, city=""))) == (422, "invalid_request")
    assert error_code(pay(visitor, body(checkout_id, city="a\x00b"))) == (422, "invalid_request")
    assert pay(visitor, body(checkout_id)).status_code == 201


@pytest.mark.parametrize(
    "email",
    [
        None,
        "",
        "maya",
        "maya@example",
        "@example.com",
        "a b@example.com",
        "a@b@example.com",
        "a\x00b@example.com",
        "maya@example.com\nBcc: x@example.com",
        "a" * 243 + "@example.com",
    ],
)
def test_an_order_needs_an_email_address(visitor: TestClient, sql: Sql, email: str | None) -> None:
    order = body(hold(visitor)) | {"email": email}
    if email is None:
        del order["email"]

    response = pay(visitor, order)

    assert error_code(response) == (422, "invalid_request")
    assert "email" in response.json()["error"]["message"]
    assert_no_order(sql)


def test_spaces_around_the_email_are_not_stored(visitor: TestClient, sql: Sql) -> None:
    assert pay(visitor, body(hold(visitor)) | {"email": f" {EMAIL} "}).status_code == 201
    assert sql("SELECT email FROM orders") == [(EMAIL,)]


def test_the_same_key_with_another_body_is_refused(visitor: TestClient, sql: Sql) -> None:
    checkout_id = hold(visitor)
    first = pay(visitor, body(checkout_id))

    changed = pay(visitor, body(checkout_id, city="Shelbyville"))

    assert error_code(changed) == (422, "idempotency_key_reused")
    changed = pay(visitor, body(checkout_id) | {"email": "other@example.com"})
    assert error_code(changed) == (422, "idempotency_key_reused")
    # Another order of the fields is the same body.
    same = pay(visitor, dict(reversed(body(checkout_id).items())))
    assert (same.status_code, same.content) == (201, first.content)
    assert sql("SELECT count(*) FROM orders") == [(1,)]


def test_the_same_key_works_for_another_checkout(visitor: TestClient, sql: Sql) -> None:
    for _ in range(2):
        assert pay(visitor, body(hold(visitor, TAPE=1))).status_code == 201

    assert sql("SELECT count(*) FROM orders") == [(2,)]


def test_another_session_learns_nothing(app: FastAPI, visitor: TestClient) -> None:
    order = body(hold(visitor))
    assert pay(visitor, order).status_code == 201

    with TestClient(app) as other:
        assert error_code(pay(other, order)) == (404, "checkout_not_found")
        assert error_code(pay(other, body(str(uuid4())))) == (404, "checkout_not_found")


def test_a_declined_payment_keeps_the_checkout_for_another_card(
    visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    checkout_id = hold(visitor)
    order = body(checkout_id)
    before = sql("SELECT status, expires_at FROM checkouts")
    provider.failure_rate = 1

    declined = pay(visitor, order)

    assert error_code(declined) == (402, "payment_declined")
    assert "not charged" in declined.json()["error"]["message"]
    assert_no_order(sql)
    assert before[0][0] == "created"
    assert sql("SELECT status, expires_at FROM checkouts") == before
    assert stock(sql) == {"GLOVES": (8, 2), "TAPE": (9, 1)}
    assert cart(visitor) == {"GLOVES": 2, "TAPE": 1}
    assert sql("SELECT status FROM payments") == [("declined",)]

    provider.failure_rate = 0
    replayed = pay(visitor, order)  # The old key keeps its answer.
    assert (replayed.status_code, replayed.json()) == (402, declined.json())
    assert replayed.headers["idempotency-replayed"] == "true"

    another_card = body(checkout_id, "other card")
    assert error_code(pay(visitor, another_card)) == (422, "idempotency_key_reused")
    assert pay(visitor, another_card, "new key").status_code == 201
    assert sql("SELECT count(*) FROM orders") == [(1,)]
    assert sql("SELECT status FROM payments ORDER BY status") == [("captured",), ("declined",)]
    assert stock(sql) == {"GLOVES": (8, 0), "TAPE": (9, 0)}


def test_after_a_declined_payment_the_holds_still_expire(
    visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    order = body(hold(visitor))
    provider.failure_rate = 1
    pay(visitor, order)
    provider.failure_rate = 0
    sql(EXPIRE)

    assert error_code(pay(visitor, order, "new key")) == (409, "checkout_not_active")
    assert_no_order(sql)


def test_an_order_takes_only_its_units_out_of_the_cart(
    visitor: TestClient, provider: RecordingProvider
) -> None:
    order = body(hold(visitor, GLOVES=2, TAPE=1))

    def shop_on() -> None:
        add(visitor, "GLOVES", 1)
        add(visitor, "MASK", 2)

    provider.meanwhile = shop_on

    assert pay(visitor, order).status_code == 201

    assert cart(visitor) == {"GLOVES": 1, "MASK": 2}


def test_a_replay_does_not_empty_the_cart_again(visitor: TestClient) -> None:
    order = body(hold(visitor))
    assert pay(visitor, order).status_code == 201
    assert cart(visitor) == {}
    add(visitor, "GLOVES", 2)  # For the next order

    replayed = pay(visitor, order)

    assert replayed.headers["idempotency-replayed"] == "true"
    assert cart(visitor) == {"GLOVES": 2}


def test_a_replay_empties_the_cart_when_the_first_request_could_not(
    app: FastAPI, visitor: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Redis fails, or the process stops, right after the order is stored."""
    order = body(hold(visitor))

    async def fail(*_: object) -> None:
        raise RedisConnectionError("Redis restarts")

    with monkeypatch.context() as patch:
        patch.setattr(app.state.carts, "take_out", fail)
        first = pay(visitor, order)
    assert first.status_code == 201
    assert cart(visitor) == {"GLOVES": 2, "TAPE": 1}

    for _ in range(2):
        assert pay(visitor, order).content == first.content
        assert cart(visitor) == {}


def test_the_cart_that_moved_during_the_payment_is_emptied(
    visitor: TestClient, provider: RecordingProvider
) -> None:
    order = body(hold(visitor))
    (shopper,) = visitor.get("/auth/sample-shoppers").json()["items"]
    provider.meanwhile = lambda: _discard(
        visitor.post("/auth/sign-in", json={"shopper_id": shopper["id"]})
    )

    assert pay(visitor, order).status_code == 201

    assert cart(visitor) == {}


def test_an_expired_checkout_is_not_charged(
    visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    order = body(hold(visitor))
    sql(EXPIRE)

    response = pay(visitor, order)

    assert error_code(response) == (409, "checkout_not_active")
    assert "expired" in response.json()["error"]["message"]
    assert pay(visitor, order).json() == response.json()
    assert provider.authorized == []
    assert_no_order(sql)


def test_holds_that_expire_during_the_payment(
    app: FastAPI, visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    order = body(hold(visitor))
    provider.meanwhile = lambda: _discard(sql(EXPIRE))

    assert error_code(pay(visitor, order)) == (409, "checkout_not_active")

    assert_no_order(sql)
    assert sql("SELECT status FROM payments") == [("void_due",)]
    retry(app, visitor)
    assert provider.voided == provider.authorized
    assert provider.captured == []
    assert sql("SELECT status FROM payments") == [("voided",)]


def test_a_product_that_leaves_the_checkout_during_the_payment(
    visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    """The authorized amount is for more than what is left, so there is no order."""
    order = body(hold(visitor))
    provider.meanwhile = lambda: _discard(sql("DELETE FROM holds WHERE product_id = 'TAPE'"))

    assert error_code(pay(visitor, order)) == (409, "checkout_not_active")

    assert_no_order(sql)
    assert sql("SELECT status FROM payments") == [("void_due",)]


def _discard(_: object) -> None:
    """For a callback that must return nothing."""


def test_a_payment_that_times_out_can_be_repeated(
    visitor: TestClient, provider: RecordingProvider, sql: Sql, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = body(hold(visitor))
    monkeypatch.setattr(service, "AUTHORIZE_SECONDS", 0.1)
    provider.delay = 5

    assert error_code(pay(visitor, order)) == (504, "payment_timeout")
    assert_no_order(sql)
    assert stock(sql) == {"GLOVES": (8, 2), "TAPE": (9, 1)}

    provider.delay = 0
    assert pay(visitor, order).status_code == 201
    assert sql("SELECT status FROM payments") == [("captured",)]


def test_a_provider_that_fails_can_be_asked_again(
    visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    order = body(hold(visitor))
    for error, answer in (
        (PaymentError("no connection"), (503, "payment_unavailable")),
        (RuntimeError("a bug"), (500, "internal_server_error")),
    ):
        provider.authorize_error = error
        assert error_code(pay(visitor, order)) == answer

    provider.authorize_error = None
    assert pay(visitor, order).status_code == 201
    assert len(set(provider.authorized)) == 1  # Always the same payment
    assert sql("SELECT count(*) FROM payments") == [(1,)]


def test_a_retry_takes_over_after_a_crash(
    visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    """The second request takes over while the first still waits, so the first must stop."""
    order = body(hold(visitor))
    answers: list[Response] = []

    def take_over() -> None:
        provider.meanwhile = None
        assert error_code(pay(visitor, order)) == (409, "checkout_in_progress")
        sql(ABANDON)
        answers.append(pay(visitor, order))

    provider.meanwhile = take_over

    late = pay(visitor, order)

    assert [answer.status_code for answer in answers] == [201]
    assert error_code(late) == (409, "checkout_in_progress")
    assert sql("SELECT count(*) FROM orders") == [(1,)]
    assert sql("SELECT status FROM payments") == [("captured",)]
    assert pay(visitor, order).content == answers[0].content


def test_an_abandoned_payment_is_closed_and_voided(
    app: FastAPI, visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    order = body(hold(visitor))
    provider.authorize_error = PaymentError("no answer")
    pay(visitor, order)

    retry(app, visitor)
    assert provider.voided == []  # The shopper can still retry.
    sql(EXPIRE)
    retry(app, visitor)

    assert provider.voided == provider.authorized
    assert sql("SELECT status FROM payments") == [("voided",)]
    assert error_code(pay(visitor, order)) == (409, "checkout_not_active")


def test_a_failed_capture_is_repeated_in_the_background(
    app: FastAPI, visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    provider.capture_error = PaymentError("no connection")
    assert pay(visitor, body(hold(visitor))).status_code == 201
    assert sql("SELECT status FROM payments") == [("capture_due",)]

    provider.capture_error = None
    retry(app, visitor)
    assert provider.captured == []  # Not within the first minute
    sql(DUE)
    retry(app, visitor)
    retry(app, visitor)

    assert provider.captured == provider.authorized
    assert sql("SELECT status, next_attempt_at FROM payments") == [("captured", None)]


def test_a_capture_that_is_refused_for_good_flags_the_order(
    visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    provider.capture_error = PaymentRefusedError("the authorization expired")

    response = pay(visitor, body(hold(visitor)))

    assert response.status_code == 201
    assert response.json()["status"] == "placed"
    assert sql("SELECT status FROM payments") == [("capture_failed",)]
    assert sql("SELECT status FROM orders") == [("payment_failed",)]
    order = visitor.get(f"/orders/{response.json()['order_id']}")
    assert order.json()["status"] == "payment_failed"


def test_an_order_that_cannot_be_stored_changes_nothing(
    visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    """The last statements of the transaction fail; the stock and the checkout go back as well."""
    order = body(hold(visitor))
    sql("ALTER TABLE outbox_events ADD CONSTRAINT broken CHECK (false)")
    try:
        assert pay(visitor, order).status_code == 500
    finally:
        sql("ALTER TABLE outbox_events DROP CONSTRAINT broken")

    assert_no_order(sql)
    assert stock(sql) == {"GLOVES": (8, 2), "TAPE": (9, 1)}
    assert provider.captured == []
    assert pay(visitor, order).status_code == 201


def test_a_replay_works_after_the_sign_in(visitor: TestClient, sql: Sql) -> None:
    guest = body(hold(visitor, TAPE=1))
    first = pay(visitor, guest)
    waiting = body(hold(visitor, TAPE=1))
    (shopper,) = visitor.get("/auth/sample-shoppers").json()["items"]
    assert visitor.post("/auth/sign-in", json={"shopper_id": shopper["id"]}).status_code == 200

    assert pay(visitor, guest).content == first.content
    assert pay(visitor, waiting).status_code == 201
    assert sql("SELECT shopper_id FROM orders ORDER BY created_at") == [(None,), ("REVIEWER",)]


def test_a_sign_in_during_the_payment_keeps_the_order(
    visitor: TestClient, provider: RecordingProvider
) -> None:
    order = body(hold(visitor))
    (shopper,) = visitor.get("/auth/sample-shoppers").json()["items"]
    provider.meanwhile = lambda: _discard(
        visitor.post("/auth/sign-in", json={"shopper_id": shopper["id"]})
    )

    assert pay(visitor, order).status_code == 201


def test_the_session_that_ordered_reads_the_order(visitor: TestClient, sql: Sql) -> None:
    placed = pay(visitor, body(hold(visitor))).json()
    # The order keeps the title, the price and the photo that were bought.
    sql(
        "UPDATE products SET title = 'New ' || title, price = 500;"
        "DELETE FROM product_images;"
        "INSERT INTO product_images SELECT id, 0, 'https://example.test/new.jpg' FROM products"
    )

    response = visitor.get(f"/orders/{placed['order_id']}")

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    del placed["checkout_id"]
    gloves, tape = placed["items"]
    assert response.json() == placed | {
        "items": [
            gloves | {"image_url": "https://example.test/first.jpg"},
            tape | {"image_url": None},
        ],
        "shipping_address": ADDRESS | {"line2": None, "region": None},
    }
    assert [item["title"] for item in placed["items"]] == ["Gloves", "Tape"]


def test_an_order_follows_every_sign_in_of_its_session(visitor: TestClient) -> None:
    order_id = pay(visitor, body(hold(visitor))).json()["order_id"]
    guest_cookie = visitor.cookies[COOKIE_NAME]
    (shopper,) = visitor.get("/auth/sample-shoppers").json()["items"]

    for _ in range(2):
        signed_in = visitor.post("/auth/sign-in", json={"shopper_id": shopper["id"]})
        assert signed_in.status_code == 200
        assert visitor.get(f"/orders/{order_id}").status_code == 200

    # The cookie from before the sign-in opens nothing any more.
    visitor.cookies.clear()
    visitor.cookies.set(COOKIE_NAME, guest_cookie)
    assert error_code(visitor.get(f"/orders/{order_id}")) == (404, "order_not_found")


def test_nobody_else_reads_the_order(app: FastAPI, visitor: TestClient) -> None:
    order_id = pay(visitor, body(hold(visitor))).json()["order_id"]
    (shopper,) = visitor.get("/auth/sample-shoppers").json()["items"]
    sign_in = {"shopper_id": shopper["id"]}
    assert visitor.post("/auth/sign-in", json=sign_in).status_code == 200

    with TestClient(app) as other:
        without_session = other.get(f"/orders/{order_id}")
        assert error_code(without_session) == (404, "order_not_found")
        assert "set-cookie" not in without_session.headers
        other.get("/auth/me")
        assert error_code(other.get(f"/orders/{order_id}")) == (404, "order_not_found")
        # Everybody can sign in as this shopper, so that is no proof.
        assert other.post("/auth/sign-in", json=sign_in).status_code == 200
        refused = other.get(f"/orders/{order_id}")
        assert error_code(refused) == (404, "order_not_found")
        # The answer does not tell that the order exists.
        assert refused.content == other.get(f"/orders/{uuid4()}").content

    assert visitor.post("/auth/sign-out").status_code == 204
    assert error_code(visitor.get(f"/orders/{order_id}")) == (404, "order_not_found")


def test_an_unknown_order_is_not_found(visitor: TestClient) -> None:
    pay(visitor, body(hold(visitor)))

    assert error_code(visitor.get(f"/orders/{uuid4()}")) == (404, "order_not_found")
    assert error_code(visitor.get("/orders/1")) == (422, "invalid_request")


def test_old_keys_are_deleted(order_settings: Settings, visitor: TestClient, sql: Sql) -> None:
    done, recent, unfinished = (hold(visitor, TAPE=1) for _ in range(3))
    sql(
        f"""INSERT INTO idempotency_keys
            (checkout_id, key, request_hash, status, response_code, response_body,
             lease_owner, lease_expires_at, completed_at, created_at)
        VALUES
            ('{done}', 'done', '', 'completed', 409, '{{}}', gen_random_uuid(), now(),
             now() - interval '25 hours', now() - interval '26 hours'),
            ('{recent}', 'recent', '', 'completed', 409, '{{}}', gen_random_uuid(), now(),
             now() - interval '23 hours', now() - interval '26 hours'),
            ('{unfinished}', 'unfinished', '', 'in_progress', NULL, NULL, gen_random_uuid(), now(),
             NULL, now() - interval '26 hours')"""  # noqa: S608
    )
    settings = order_settings.model_copy(update={"hold_sweep_seconds": 0.1})

    with TestClient(create_app(settings)):
        deadline = time.monotonic() + 10
        while len(sql("SELECT key FROM idempotency_keys")) == 3:
            assert time.monotonic() < deadline, "the old key was not deleted"
            time.sleep(0.1)

    assert sql("SELECT key FROM idempotency_keys ORDER BY key") == [("recent",), ("unfinished",)]


def cancel(client: TestClient, checkout_id: str) -> Response:
    return client.post(f"/checkout/{checkout_id}/cancel")


def test_cancel_releases_the_holds_and_can_be_repeated(
    app: FastAPI, visitor: TestClient, sql: Sql
) -> None:
    checkout_id = hold(visitor)

    with TestClient(app) as other:
        assert error_code(cancel(other, checkout_id)) == (404, "checkout_not_found")
    assert stock(sql) == {"GLOVES": (8, 2), "TAPE": (9, 1)}

    assert [cancel(visitor, checkout_id).status_code for _ in range(2)] == [204, 204]
    assert stock(sql) == FULL
    assert error_code(pay(visitor, body(checkout_id))) == (409, "checkout_not_active")


def test_a_checkout_with_an_order_cannot_be_canceled(visitor: TestClient, sql: Sql) -> None:
    checkout_id = hold(visitor)
    pay(visitor, body(checkout_id))

    assert error_code(cancel(visitor, checkout_id)) == (409, "checkout_completed")
    assert stock(sql) == {"GLOVES": (8, 0), "TAPE": (9, 0)}


def test_cancel_during_the_payment_gives_no_order(
    visitor: TestClient, provider: RecordingProvider, sql: Sql
) -> None:
    checkout_id = hold(visitor)
    provider.meanwhile = lambda: _discard(cancel(visitor, checkout_id))

    assert error_code(pay(visitor, body(checkout_id))) == (409, "checkout_not_active")
    assert_no_order(sql)
    assert stock(sql) == FULL
    assert sql("SELECT status FROM payments") == [("void_due",)]
