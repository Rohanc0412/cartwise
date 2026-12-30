"""Stock on hold in a real Postgres: no overselling, expiry, and the race of the naive mode."""

import asyncio
from collections import Counter
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
from uuid import UUID, uuid4

import asyncpg
import pytest
from commerce_api.db import open_sessions
from commerce_api.inventory.holds import (
    InventoryMode,
    OutOfStockError,
    Reservation,
    ShortItem,
    adjust_stock,
    confirm,
    move_checkouts,
    release,
    release_expired,
    reserve,
)
from commerce_api.inventory.sweeper import sweeping
from commerce_api.settings import Settings
from container_fixtures import connect_postgres
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from scripts.invariants import find_violations, main

type Sessions = async_sessionmaker[AsyncSession]

BUYERS = 200
PRODUCTS = ("P1", "P2", "P3")
TTL = 600

RESET = """
TRUNCATE checkouts CASCADE;
DELETE FROM inventory;
DELETE FROM products;
INSERT INTO products
    (id, title, description, features, price, average_rating, rating_count, created_at)
SELECT 'P' || n, 'Product ' || n, '', '[]', n + 0.99, 4.5, 10, now() FROM generate_series(1, 3) n;
INSERT INTO inventory VALUES ('P1', 50, 0, 1), ('P2', 10, 0, 1), ('P3', 10, 0, 1);
INSERT INTO stock_adjustments (product_id, delta, reason)
SELECT product_id, available, 'initial load' FROM inventory;
"""

ADD_ORDER = (
    """INSERT INTO orders (id, checkout_id, session_hash, status, total, shipping_address)
        VALUES (:id, :id, '', 'placed', 0, '{}')""",
    """INSERT INTO order_items (order_id, hold_id, product_id, title, unit_price, quantity)
        SELECT :id, id, product_id, '', unit_price, quantity FROM holds
        WHERE checkout_id = :id""",
)


@pytest.fixture(scope="session")
def holds_settings(new_database: Callable[[str], Settings]) -> Settings:
    return new_database("holds")


@pytest.fixture
async def database(holds_settings: Settings) -> AsyncIterator[asyncpg.Connection]:
    """A connection of its own, to look at the tables from outside the code under test."""
    url = holds_settings.database_url.set(drivername="postgresql")
    connection = await connect_postgres(url.render_as_string(hide_password=False))
    await connection.execute(RESET)
    yield connection
    await connection.close()


@pytest.fixture
async def sessions(
    holds_settings: Settings,
    database: asyncpg.Connection,  # noqa: ARG001
) -> AsyncIterator[Sessions]:
    async with open_sessions(holds_settings.database_url) as sessions:
        yield sessions


async def hold(
    sessions: Sessions,
    visitor: str,
    quantities: dict[str, int],
    ttl: int = TTL,
    mode: InventoryMode = "atomic",
) -> Reservation:
    async with sessions.begin() as session:
        return await reserve(session, visitor, quantities, ttl_seconds=ttl, mode=mode)


async def sell(session: AsyncSession, checkout_id: UUID, visitor: str) -> bool:
    """Confirm a checkout and add its order, because sold units are counted in the orders."""
    if not await confirm(session, checkout_id, visitor):
        return False
    for statement in ADD_ORDER:
        await session.execute(text(statement), {"id": checkout_id})
    return True


async def stock(database: asyncpg.Connection, product_id: str = "P1") -> tuple[int, int]:
    row = await database.fetchrow(
        "SELECT available, reserved FROM inventory WHERE product_id = $1", product_id
    )
    assert row is not None
    return row["available"], row["reserved"]


async def status(database: asyncpg.Connection, checkout_id: UUID) -> str:
    return str(await database.fetchval("SELECT status FROM checkouts WHERE id = $1", checkout_id))


async def violations(database: asyncpg.Connection) -> list[str]:
    return await find_violations(database)


async def buy_at_once(sessions: Sessions, mode: InventoryMode) -> int:
    """Let many sessions reserve one unit each; return how many got it."""

    async def buy(number: int) -> bool:
        try:
            await hold(sessions, f"buyer-{number}", {"P1": 1}, mode=mode)
        except OutOfStockError:
            return False
        return True

    return sum(await asyncio.gather(*(buy(number) for number in range(BUYERS))))


async def test_concurrency_atomic_mode_never_oversells(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    assert await buy_at_once(sessions, "atomic") == 50

    assert await stock(database) == (0, 50)
    assert await violations(database) == []


async def test_concurrency_naive_mode_oversells(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    # If this fails, the test above proves nothing.
    assert await buy_at_once(sessions, "naive") > 50

    assert any("P1" in violation for violation in await violations(database))


async def test_concurrency_of_mixed_changes_keeps_the_invariants(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    # Products in opposite orders, replaced checkouts, cancels, sales and sweeps, all at once:
    # a missing lock order would show as a deadlock.
    async def shop(number: int) -> None:
        visitor = f"visitor-{number % 20}"
        products = ["P1", "P2", "P3"] if number % 2 else ["P3", "P1"]
        try:
            held = await hold(sessions, visitor, dict.fromkeys(products, 1 + number % 3))
        except OutOfStockError:
            return
        async with sessions.begin() as session:
            if number % 4 == 0:
                await release(session, held.checkout_id, visitor)
            elif number % 4 == 1:
                await sell(session, held.checkout_id, visitor)
            elif number % 4 == 2:
                await release_expired(session)

    await asyncio.gather(*(shop(number) for number in range(BUYERS)))

    assert await violations(database) == []
    per_session = await database.fetch(
        "SELECT count(*) FROM checkouts WHERE status = 'created' GROUP BY session_hash"
    )
    assert all(row["count"] == 1 for row in per_session)


async def test_concurrency_within_one_session_leaves_one_active_checkout(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    await asyncio.gather(*(hold(sessions, "visitor", {"P1": 5}) for _ in range(20)))

    assert await stock(database) == (45, 5)
    statuses = await database.fetch("SELECT status FROM checkouts")
    assert Counter(row["status"] for row in statuses) == {"created": 1, "released": 19}
    assert await violations(database) == []


async def test_a_hold_keeps_the_price_and_only_a_hash_of_the_session(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    held = await hold(sessions, "visitor", {"P2": 2, "P1": 1})
    await database.execute("UPDATE products SET price = 100")

    rows = await database.fetch("SELECT product_id, quantity, unit_price FROM holds ORDER BY 1")
    assert [tuple(row) for row in rows] == [
        ("P1", 1, Decimal("1.99")),
        ("P2", 2, Decimal("2.99")),
    ]
    assert held.unit_prices == {"P1": Decimal("1.99"), "P2": Decimal("2.99")}
    seconds = await database.fetchval(
        "SELECT extract(epoch FROM expires_at - created_at)::int FROM checkouts"
    )
    assert seconds == TTL
    assert "visitor" not in str(await database.fetch("SELECT * FROM checkouts"))


async def test_a_short_item_takes_nothing_and_every_short_item_is_reported(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    await database.execute("UPDATE inventory SET available = 1 WHERE product_id <> 'P1'")

    with pytest.raises(OutOfStockError) as error:
        await hold(sessions, "visitor", {"P1": 1, "P2": 2, "P3": 3})

    assert error.value.short_items == [ShortItem("P2", 2, 1), ShortItem("P3", 3, 1)]
    assert [await stock(database, product) for product in PRODUCTS] == [(50, 0), (1, 0), (1, 0)]
    assert await database.fetchval("SELECT count(*) FROM checkouts") == 0


async def test_a_new_checkout_can_use_the_units_of_the_old_one(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    first = await hold(sessions, "visitor", {"P2": 5})
    await hold(sessions, "other", {"P2": 5})

    second = await hold(sessions, "visitor", {"P2": 4, "P3": 1})

    assert await status(database, first.checkout_id) == "released"
    assert await status(database, second.checkout_id) == "created"
    assert await stock(database, "P2") == (1, 9)


async def test_a_new_checkout_that_fails_keeps_the_old_one(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    first = await hold(sessions, "visitor", {"P2": 2})

    with pytest.raises(OutOfStockError):
        await hold(sessions, "visitor", {"P2": 1, "P3": 11})

    assert await status(database, first.checkout_id) == "created"
    assert await stock(database, "P2") == (8, 2)


async def test_a_checkout_is_confirmed_or_released_only_once(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    sold = await hold(sessions, "buyer", {"P1": 2})
    canceled = await hold(sessions, "visitor", {"P1": 3})

    async with sessions.begin() as session:
        assert not await confirm(session, sold.checkout_id, "visitor")  # Of another session
        assert not await release(session, sold.checkout_id, "visitor")
        assert not await confirm(session, uuid4(), "buyer")
        assert await sell(session, sold.checkout_id, "buyer")
        assert await release(session, canceled.checkout_id, "visitor")
        for change in (confirm, release):
            assert not await change(session, sold.checkout_id, "buyer")
            assert not await change(session, canceled.checkout_id, "visitor")

    assert await stock(database) == (48, 0)
    assert await status(database, sold.checkout_id) == "confirmed"
    assert await status(database, canceled.checkout_id) == "released"
    assert await violations(database) == []


async def test_an_expired_checkout_cannot_be_confirmed_and_returns_its_stock(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    held = await hold(sessions, "visitor", {"P1": 2, "P2": 1}, ttl=1)
    lasting = await hold(sessions, "other", {"P1": 1})
    async with sessions.begin() as session:
        assert await release_expired(session) == 0
    await asyncio.sleep(1.1)

    assert any("expired" in violation for violation in await violations(database))
    async with sessions.begin() as session:
        assert not await confirm(session, held.checkout_id, "visitor")
    async with sessions.begin() as session:
        assert await release_expired(session) == 1

    assert await status(database, held.checkout_id) == "expired"
    assert await status(database, lasting.checkout_id) == "created"
    assert (await stock(database), await stock(database, "P2")) == ((49, 1), (10, 0))
    assert await violations(database) == []


async def test_several_sweepers_return_the_stock_once_without_waiting(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    for number in range(10):
        await hold(sessions, f"visitor-{number}", {"P1": 1})
    await database.execute("UPDATE checkouts SET expires_at = now()")

    async def sweep() -> int:
        async with sessions.begin() as session:
            return await release_expired(session)

    async with database.transaction():
        # A payment holds one of them; the sweepers skip it.
        await database.execute("SELECT FROM checkouts LIMIT 1 FOR UPDATE")
        async with asyncio.timeout(5):
            assert sum(await asyncio.gather(*(sweep() for _ in range(5)))) == 9
    assert await sweep() == 1

    assert await stock(database) == (50, 0)


async def test_the_background_task_sweeps_and_survives_a_failure(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    held = await hold(sessions, "visitor", {"P1": 2}, ttl=1)
    failures = 0

    @asynccontextmanager
    async def begin() -> AsyncIterator[AsyncSession]:
        nonlocal failures
        if not failures:
            failures += 1
            raise OSError("Postgres restarts")
        async with sessions.begin() as session:
            yield session

    async with sweeping(begin, interval_seconds=0.1), asyncio.timeout(10):
        while await status(database, held.checkout_id) != "expired":
            await asyncio.sleep(0.05)

    assert failures == 1
    assert await stock(database) == (50, 0)


async def test_moving_checkouts_can_be_repeated_and_retried(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    held = await hold(sessions, "guest", {"P1": 2})

    # The first sign-in fails after the move, so the visitor is still "guest". The retry succeeds.
    for new_id in ("failed", "failed", "shopper"):
        async with sessions.begin() as session:
            await move_checkouts(session, "guest", new_id)

    async with sessions.begin() as session:
        assert not await confirm(session, held.checkout_id, "failed")
        assert await confirm(session, held.checkout_id, "shopper")
    assert await stock(database) == (48, 0)


async def test_after_a_failed_sign_in_the_guest_still_owns_the_checkout(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    first = await hold(sessions, "guest", {"P1": 2})
    async with sessions.begin() as session:
        await move_checkouts(session, "guest", "failed")

    second = await hold(sessions, "guest", {"P1": 3})

    assert await status(database, first.checkout_id) == "released"
    async with sessions.begin() as session:
        assert await confirm(session, second.checkout_id, "guest")
    assert await stock(database) == (47, 0)


async def test_a_product_that_leaves_the_catalog_leaves_its_checkout(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    held = await hold(sessions, "visitor", {"P1": 2, "P2": 1})

    await database.execute("DELETE FROM inventory WHERE product_id = 'P2'")
    await database.execute("DELETE FROM products WHERE id = 'P2'")

    assert await violations(database) == []
    async with sessions.begin() as session:
        assert await confirm(session, held.checkout_id, "visitor")
    assert await stock(database) == (48, 0)


async def test_an_adjustment_keeps_the_invariants_and_is_recorded(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    sold = await hold(sessions, "buyer", {"P1": 2})
    async with sessions.begin() as session:
        await sell(session, sold.checkout_id, "buyer")
    await hold(sessions, "visitor", {"P1": 3})

    async with sessions.begin() as session:
        await adjust_stock(session, "P1", 20, "restock")
        await adjust_stock(session, "P1", -65, "flash sale")

    assert await stock(database) == (0, 3)
    assert await violations(database) == []
    rows = await database.fetch(
        "SELECT delta, reason FROM stock_adjustments WHERE product_id = 'P1' ORDER BY id"
    )
    assert [tuple(row) for row in rows] == [
        (50, "initial load"),
        (20, "restock"),
        (-65, "flash sale"),
    ]


@pytest.mark.parametrize(("product_id", "delta"), [("P2", -9), ("NOTHING", 1)])
async def test_an_impossible_adjustment_changes_nothing_and_keeps_the_invariants(
    sessions: Sessions, database: asyncpg.Connection, product_id: str, delta: int
) -> None:
    await hold(sessions, "visitor", {"P2": 2})  # 8 are left; held units cannot be removed.

    with pytest.raises(ValueError, match=product_id):
        async with sessions.begin() as session:
            await adjust_stock(session, product_id, delta, "count")

    assert await stock(database, "P2") == (8, 2)
    assert await database.fetchval("SELECT count(*) FROM stock_adjustments") == 3
    assert await violations(database) == []


async def test_concurrency_of_adjustments_and_holds_keeps_the_invariants(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    async def restock() -> None:
        async with sessions.begin() as session:
            await adjust_stock(session, "P1", 1, "restock")

    results = await asyncio.gather(buy_at_once(sessions, "atomic"), *(restock() for _ in range(30)))

    available, reserved = await stock(database)
    assert reserved == results[0]
    assert available + reserved == 80
    assert await violations(database) == []


@pytest.fixture
def environment(holds_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    """The settings that a command reads."""
    monkeypatch.setenv("POSTGRES_HOST", holds_settings.postgres_host)
    monkeypatch.setenv("POSTGRES_PORT", str(holds_settings.postgres_port))
    monkeypatch.setenv("POSTGRES_USER", holds_settings.postgres_user)
    monkeypatch.setenv("POSTGRES_PASSWORD", holds_settings.postgres_password.get_secret_value())
    monkeypatch.setenv("POSTGRES_DB", holds_settings.postgres_db)


@pytest.mark.usefixtures("environment")
async def test_the_invariants_command_fails_after_a_direct_update(
    sessions: Sessions,
    database: asyncpg.Connection,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await hold(sessions, "visitor", {"P1": 2})
    assert await asyncio.to_thread(main) == 0

    await database.execute("UPDATE inventory SET available = available - 1 WHERE product_id = 'P2'")
    assert await asyncio.to_thread(main) == 1
    assert "P2" in capsys.readouterr().out


async def test_the_invariants_need_an_order_for_every_sold_unit(
    sessions: Sessions, database: asyncpg.Connection
) -> None:
    held = await hold(sessions, "visitor", {"P1": 2})
    async with sessions.begin() as session:
        await confirm(session, held.checkout_id, "visitor")

    (violation,) = await violations(database)

    assert "P1" in violation


async def test_the_invariants_compare_reserved_with_the_active_holds(
    database: asyncpg.Connection,
) -> None:
    await database.execute(
        "UPDATE inventory SET available = 9, reserved = 1 WHERE product_id = 'P3'"
    )

    (violation,) = await violations(database)

    assert "P3" in violation
