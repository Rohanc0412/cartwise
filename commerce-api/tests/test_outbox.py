"""Every order has exactly one event, which reaches the topic at least once."""

import asyncio
import json
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import timedelta
from typing import Any

import pytest
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from commerce_api.db import open_sessions
from commerce_api.main import create_app
from commerce_api.orders import outbox
from commerce_api.orders.outbox import BATCH, TOPIC, Publisher, next_delay, publishing
from commerce_api.settings import Settings
from container_fixtures import connect_postgres
from fastapi.testclient import TestClient
from httpx2 import Response
from redis import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PRODUCTS = """
INSERT INTO products
    (id, title, description, features, price, average_rating, rating_count, created_at)
VALUES ('GLOVES', 'Gloves', '', '[]', 19.99, 4.5, 10, now());
INSERT INTO inventory (product_id, available, reserved, version) VALUES ('GLOVES', 0, 0, 0);
"""
# Runs before every test.
RESET = """
TRUNCATE checkouts, outbox_events CASCADE;
UPDATE inventory SET reserved = 0, available = 10;
"""
ADDRESS = {
    "name": "Maya Torres",
    "line1": "1 Main Street",
    "city": "Springfield",
    "postal_code": "12345",
    "country": "US",
}
# Nothing listens on this port.
NO_BROKER = "127.0.0.1:1"
WEEK = timedelta(days=7)

type Sql = Callable[[str], list[tuple[Any, ...]]]
type Sessions = async_sessionmaker[AsyncSession]


async def _execute(settings: Settings, statement: str) -> list[tuple[Any, ...]]:
    url = settings.database_url.set(drivername="postgresql")
    connection = await connect_postgres(url.render_as_string(hide_password=False))
    try:
        if statement.startswith("SELECT") or "RETURNING" in statement:
            return [tuple(row) for row in await connection.fetch(statement)]
        await connection.execute(statement)
        return []
    finally:
        await connection.close()


@pytest.fixture(scope="session")
def outbox_settings(
    new_database: Callable[[str], Settings], redis_address: dict[str, str | int]
) -> Settings:
    """Settings of an app that never publishes by itself."""
    settings = new_database("outbox").model_copy(update=redis_address)
    asyncio.run(_execute(settings, PRODUCTS))
    return settings


@pytest.fixture
def sql(outbox_settings: Settings) -> Sql:
    asyncio.run(_execute(outbox_settings, RESET))
    return lambda statement: asyncio.run(_execute(outbox_settings, statement))


@pytest.fixture
def visitor(outbox_settings: Settings, redis: Redis, sql: Sql) -> Iterator[TestClient]:  # noqa: ARG001
    with TestClient(create_app(outbox_settings), raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
async def sessions(outbox_settings: Settings) -> AsyncIterator[Sessions]:
    await _execute(outbox_settings, RESET)
    async with open_sessions(outbox_settings.database_url) as sessions:
        yield sessions


def hold(client: TestClient) -> dict[str, Any]:
    client.post("/cart/items", json={"product_id": "GLOVES", "quantity": 1})
    response = client.post("/checkout/holds")
    assert response.status_code == 201, response.text
    return {
        "checkout_id": response.json()["checkout_id"],
        "payment_token": "card",
        "email": "maya@example.com",
        "shipping_address": ADDRESS,
    }


def pay(client: TestClient, order: dict[str, Any]) -> Response:
    return client.post("/checkout", json=order, headers={"Idempotency-Key": "key"})


async def add_events(settings: Settings, count: int, padding: int = 0) -> list[str]:
    """Store events of invented orders and return their ids."""
    rows = await _execute(
        settings,
        "INSERT INTO outbox_events (event_id, type, payload)"  # noqa: S608
        " SELECT gen_random_uuid(), 'order.placed', jsonb_build_object("
        f"'order_id', gen_random_uuid(), 'padding', repeat('x', {padding}))"
        f" FROM generate_series(1, {count}) RETURNING event_id::text",
    )
    return [event_id for (event_id,) in rows]


async def unpublished(settings: Settings) -> int:
    rows = await _execute(settings, "SELECT count(*) FROM outbox_events WHERE published_at IS NULL")
    count: int = rows[0][0]
    return count


async def wait_until_published(settings: Settings, timeout: float = 30) -> None:
    async with asyncio.timeout(timeout):
        while await unpublished(settings):
            await asyncio.sleep(0.05)


async def read_topic(servers: str) -> list[tuple[str, dict[str, Any]]]:
    """Return the key and the content of every message, also of those of the other tests."""
    messages: list[tuple[str, dict[str, Any]]] = []
    async with AIOKafkaConsumer(
        TOPIC, bootstrap_servers=servers, auto_offset_reset="earliest"
    ) as consumer:
        ends = await consumer.end_offsets(consumer.assignment())
        while any([await consumer.position(partition) < end for partition, end in ends.items()]):
            for records in (await consumer.getmany(timeout_ms=500)).values():
                messages += [(record.key.decode(), json.loads(record.value)) for record in records]
    return messages


async def deliveries(servers: str, event_ids: list[str]) -> Counter[str]:
    """Count how often each of the events is in the topic."""
    wanted = set(event_ids)
    return Counter(
        event["event_id"] for _, event in await read_topic(servers) if event["event_id"] in wanted
    )


def test_an_order_writes_one_event_in_its_transaction(visitor: TestClient, sql: Sql) -> None:
    order = hold(visitor)

    first, replay = pay(visitor, order), pay(visitor, order)

    assert (first.status_code, replay.status_code) == (201, 201)
    # xmin is the transaction that wrote the row.
    assert sql(
        "SELECT e.type, e.payload->>'order_id', e.xmin = o.xmin, e.published_at"
        " FROM outbox_events e CROSS JOIN orders o"
    ) == [("order.placed", first.json()["order_id"], True, None)]


def test_an_order_that_is_rolled_back_leaves_no_event(visitor: TestClient, sql: Sql) -> None:
    """The payment is updated after the event is stored, so its failure must undo the event."""
    order = hold(visitor)
    sql("ALTER TABLE payments ADD CONSTRAINT broken CHECK (status <> 'capture_due')")
    try:
        assert pay(visitor, order).status_code == 500
    finally:
        sql("ALTER TABLE payments DROP CONSTRAINT broken")

    assert sql("SELECT count(*) FROM orders") == [(0,)]
    assert sql("SELECT count(*) FROM outbox_events") == [(0,)]


def test_the_api_publishes_an_order(
    outbox_settings: Settings,
    redis: Redis,  # noqa: ARG001
    sql: Sql,
    kafka_servers: str,
) -> None:
    settings = outbox_settings.model_copy(
        update={"kafka_bootstrap_servers": kafka_servers, "outbox_publish_seconds": 0.1}
    )
    with TestClient(create_app(settings)) as client:
        order = pay(client, hold(client)).json()
        asyncio.run(wait_until_published(settings))

    ((event_id, created_at),) = sql("SELECT event_id::text, created_at FROM outbox_events")
    messages = [m for m in asyncio.run(read_topic(kafka_servers)) if m[0] == order["order_id"]]
    assert messages == [
        (
            order["order_id"],
            {
                "event_id": event_id,
                "type": "order.placed",
                "created_at": created_at.isoformat(),
                "payload": {**order, "shopper_id": None},
            },
        )
    ]


async def test_a_publisher_that_stops_in_a_batch_loses_nothing(
    outbox_settings: Settings,
    sessions: Sessions,
    kafka_servers: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It stops when Redpanda has 30 events of a batch and Postgres does not know it yet."""
    event_ids = await add_events(outbox_settings, 2 * BATCH + 50)
    send = AIOKafkaProducer.send_and_wait
    sent = 0
    in_batch = asyncio.Event()

    async def send_30(self: AIOKafkaProducer, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        nonlocal sent
        sent += 1
        if sent > 30:
            await asyncio.Event().wait()  # Never answers.
        result = await send(self, *args, **kwargs)
        if len(await deliveries(kafka_servers, event_ids)) == 30:
            in_batch.set()
        return result

    with monkeypatch.context() as patch:
        patch.setattr(AIOKafkaProducer, "send_and_wait", send_30)
        async with publishing(sessions, kafka_servers, 0.05, WEEK), asyncio.timeout(60):
            await in_batch.wait()
    assert await unpublished(outbox_settings) == len(event_ids)

    async with publishing(sessions, kafka_servers, 0.05, WEEK):
        await wait_until_published(outbox_settings)

    delivered = await deliveries(kafka_servers, event_ids)
    assert set(delivered) == set(event_ids)
    # The first 30 were sent again, with the same ids.
    assert delivered.total() == len(event_ids) + 30


async def test_two_publishers_share_the_events(
    outbox_settings: Settings, sessions: Sessions, kafka_servers: str
) -> None:
    event_ids = await add_events(outbox_settings, 2 * BATCH)
    publishers = [Publisher(sessions, kafka_servers) for _ in range(2)]
    try:
        async with asyncio.timeout(30):
            while await unpublished(outbox_settings):
                await asyncio.gather(*(publisher.publish_batch() for publisher in publishers))
    finally:
        for publisher in publishers:
            await publisher.close()

    assert await deliveries(kafka_servers, event_ids) == Counter(event_ids)


async def test_an_event_that_cannot_be_sent_does_not_stop_the_others(
    outbox_settings: Settings, sessions: Sessions, kafka_servers: str
) -> None:
    too_large = await add_events(outbox_settings, 1, padding=2_000_000)
    event_ids = await add_events(outbox_settings, 3)
    publisher = Publisher(sessions, kafka_servers)
    try:
        result = await publisher.publish_batch()
    finally:
        await publisher.close()

    assert (result.delivered, result.failed) == (3, 1)
    assert await deliveries(kafka_servers, event_ids + too_large) == Counter(event_ids)
    assert await unpublished(outbox_settings) == 1


def test_orders_work_without_a_broker(
    outbox_settings: Settings,
    redis: Redis,  # noqa: ARG001
    sql: Sql,
    kafka_servers: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0
    publish = Publisher.publish_batch

    async def count(self: Publisher) -> outbox.Result:
        nonlocal attempts
        try:
            return await publish(self)
        except Exception:
            attempts += 1
            raise

    monkeypatch.setattr(Publisher, "publish_batch", count)
    settings = outbox_settings.model_copy(
        update={"kafka_bootstrap_servers": NO_BROKER, "outbox_publish_seconds": 0.05}
    )
    with TestClient(create_app(settings)) as client:
        assert pay(client, hold(client)).status_code == 201
        deadline = time.monotonic() + 30
        while attempts < 2 and time.monotonic() < deadline:
            assert client.get("/ready").status_code == 200
            time.sleep(0.05)
    assert attempts >= 2
    assert sql("SELECT published_at FROM outbox_events") == [(None,)]

    settings = settings.model_copy(update={"kafka_bootstrap_servers": kafka_servers})
    with TestClient(create_app(settings)):
        asyncio.run(wait_until_published(settings))
    ((event_id,),) = sql("SELECT event_id::text FROM outbox_events")
    assert asyncio.run(deliveries(kafka_servers, [event_id])) == {event_id: 1}


async def add_aged_events(settings: Settings, type_: str, count: int, published: str) -> None:
    await _execute(
        settings,
        "INSERT INTO outbox_events (event_id, type, payload, created_at, published_at)"  # noqa: S608
        " SELECT gen_random_uuid(), "
        f"'{type_}', jsonb_build_object('order_id', gen_random_uuid()), now() - interval '30 days',"
        f" {published} FROM generate_series(1, {count})",
    )


async def test_old_published_events_are_deleted_in_batches(
    outbox_settings: Settings, sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(outbox, "DELETE_BATCH", 10)
    await add_aged_events(outbox_settings, "old", 25, "now() - interval '7 days 1 minute'")
    await add_aged_events(outbox_settings, "recent", 3, "now() - interval '6 days 23 hours'")
    await add_aged_events(outbox_settings, "unpublished", 3, "NULL")
    publisher = Publisher(sessions, NO_BROKER)

    assert [await publisher.delete_published(WEEK) for _ in range(4)] == [10, 10, 5, 0]

    left = await _execute(outbox_settings, "SELECT type FROM outbox_events")
    assert Counter(type_ for (type_,) in left) == {"recent": 3, "unpublished": 3}


async def test_the_api_deletes_old_events_but_no_unpublished_ones(
    outbox_settings: Settings,
    sessions: Sessions,  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The broker is down, so the unpublished event stays; the cleanup needs several rounds."""
    monkeypatch.setattr(outbox, "DELETE_BATCH", 2)
    await add_aged_events(outbox_settings, "old", 3, "now() - interval '3 days'")
    await add_aged_events(outbox_settings, "recent", 1, "now() - interval '1 day'")
    await add_aged_events(outbox_settings, "unpublished", 1, "NULL")
    settings = outbox_settings.model_copy(
        update={
            "kafka_bootstrap_servers": NO_BROKER,
            "outbox_publish_seconds": 0.05,
            "outbox_retention_days": 2,
        }
    )
    old = "SELECT count(*) FROM outbox_events WHERE type = 'old'"

    app = create_app(settings)
    async with app.router.lifespan_context(app), asyncio.timeout(30):
        while await _execute(settings, old) != [(0,)]:
            await asyncio.sleep(0.05)

    left = await _execute(settings, "SELECT type FROM outbox_events ORDER BY type")
    assert left == [("recent",), ("unpublished",)]


def test_the_delay_grows_while_publishing_fails() -> None:
    delays = [1.0]
    for _ in range(6):
        delays.append(next_delay(delays[-1], 1, None))

    assert delays == [1, 2, 4, 8, 16, 30, 30]
    assert next_delay(30, 1, outbox.Result(delivered=0, failed=1)) == 30
    assert next_delay(30, 1, outbox.Result(delivered=1, failed=1)) == 1
    assert next_delay(30, 1, outbox.Result(delivered=0, failed=0)) == 1
    # More events are probably waiting after a full batch.
    assert next_delay(1, 1, outbox.Result(delivered=BATCH, failed=0)) == 0
    assert next_delay(0, 1, None) == 1
