"""The only code that changes existing stock. docs/decisions/0001 explains the rules.

Every function works in the transaction of the caller, who commits it. Locks are always taken in
the same order, so that there are no deadlocks: the session, its checkout, then the inventory rows
sorted by product ID.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, func, insert, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from commerce_api.models import Checkout, Hold, Inventory, Product, StockAdjustment
from commerce_api.sessions.store import hash_session_id

type InventoryMode = Literal["atomic", "naive"]

EXPIRE_BATCH = 100
# So that buyers in a long queue for one product do not use up the database connections.
LIMIT_WAITING = text("SET LOCAL lock_timeout = '2s'")
ACTIVE = Checkout.status == "created"


@dataclass(frozen=True)
class ShortItem:
    product_id: str
    requested: int
    available: int


class OutOfStockError(Exception):
    """Some items are short. The caller must roll back, because others are already taken."""

    def __init__(self, short_items: list[ShortItem]) -> None:
        super().__init__(f"not enough stock of {', '.join(i.product_id for i in short_items)}")
        self.short_items = short_items


@dataclass(frozen=True)
class Reservation:
    checkout_id: UUID
    expires_at: datetime
    unit_prices: dict[str, Decimal]


def owned_by(session_id: str) -> ColumnElement[bool]:
    """The checkouts of a session, also those that a failed sign-in moved: see move_checkouts."""
    hashed = hash_session_id(session_id)
    return or_(Checkout.session_hash == hashed, Checkout.previous_session_hash == hashed)


def available_to(session_id: str) -> ColumnElement[int]:
    """The stock that a session can get, for a query of Product with an outer join of Inventory.

    It includes the units that the session holds itself, because its next checkout releases them.
    """
    own = (
        select(func.coalesce(func.sum(Hold.quantity), 0))
        .join(Checkout, Checkout.id == Hold.checkout_id)
        .where(Hold.product_id == Product.id, ACTIVE, owned_by(session_id))
        .correlate(Product)
        .scalar_subquery()
    )
    return func.coalesce(Inventory.available, 0) + own


async def reserve(
    session: AsyncSession,
    session_id: str,
    quantities: Mapping[str, int],
    *,
    ttl_seconds: int,
    mode: InventoryMode = "atomic",
) -> Reservation:
    """Hold all items for a new checkout, which replaces the active checkout of the session.

    Raise OutOfStockError with all items that are short.
    """
    await session.execute(LIMIT_WAITING)
    await _lock_session(session, session_id)
    _, old = await _close(session, "released", owned_by(session_id))
    created = await session.execute(
        insert(Checkout)
        .values(
            id=uuid4(),
            session_hash=hash_session_id(session_id),
            status="created",
            expires_at=func.now() + timedelta(seconds=ttl_seconds),
        )
        .returning(Checkout.id, Checkout.expires_at)
    )
    checkout_id, expires_at = created.one()

    # Read after the changes above: from then on, no load of a catalog can discontinue a product.
    prices = await session.execute(
        select(Product.id, Product.price).where(
            Product.id.in_(quantities), Product.discontinued_at.is_(None)
        )
    )
    unit_prices = dict(prices.all())

    take = _take if mode == "atomic" else _take_naive
    short_items = []
    # One pass over the old and the new items keeps the order of the locks.
    for product_id in sorted(old.keys() | quantities.keys()):
        if product_id in old:
            await _return(session, product_id, old[product_id])
        if product_id in quantities:
            quantity = quantities[product_id]
            if product_id not in unit_prices:
                short_items.append(ShortItem(product_id, quantity, 0))
            elif not await take(session, product_id, quantity):
                available = await _available(session, product_id)
                short_items.append(ShortItem(product_id, quantity, available))
    if short_items:
        raise OutOfStockError(short_items)

    await session.execute(
        insert(Hold),
        [
            {
                "checkout_id": checkout_id,
                "product_id": product_id,
                "quantity": quantity,
                "unit_price": unit_prices[product_id],
            }
            for product_id, quantity in quantities.items()
        ],
    )
    return Reservation(checkout_id, expires_at, unit_prices)


async def confirm(session: AsyncSession, checkout_id: UUID, session_id: str) -> bool:
    """Sell the units of a checkout. False when it is not active, or not of this session."""
    await session.execute(LIMIT_WAITING)
    count, quantities = await _close(
        session,
        "confirmed",
        Checkout.id == checkout_id,
        owned_by(session_id),
        Checkout.expires_at > func.now(),
    )
    for product_id in sorted(quantities):
        await session.execute(
            update(Inventory)
            .where(Inventory.product_id == product_id)
            .values(
                reserved=Inventory.reserved - quantities[product_id],
                version=Inventory.version + 1,
            )
        )
    return count == 1


async def release(session: AsyncSession, checkout_id: UUID, session_id: str) -> bool:
    """Return the units of a checkout. False when it is not active, or not of this session."""
    await session.execute(LIMIT_WAITING)
    count, quantities = await _close(
        session, "released", Checkout.id == checkout_id, owned_by(session_id)
    )
    await _return_all(session, quantities)
    return count == 1


async def release_expired(session: AsyncSession) -> int:
    """Return the units of up to EXPIRE_BATCH expired checkouts; the result is their number.

    Several processes can run it at once: each skips the checkouts that another one has locked.
    """
    expired = await session.scalars(
        select(Checkout.id)
        .where(ACTIVE, Checkout.expires_at <= func.now())
        .order_by(Checkout.expires_at)
        .limit(EXPIRE_BATCH)
        .with_for_update(skip_locked=True)
    )
    count, quantities = await _close(session, "expired", Checkout.id.in_(expired.all()))
    await _return_all(session, quantities)
    return count


async def move_checkouts(session: AsyncSession, old_id: str, new_id: str) -> None:
    """Give all checkouts of the old session to the new one; it is safe to repeat.

    When a sign-in fails after this, the visitor keeps the old ID, and a retry gets yet another new
    one. So the checkouts stay with the old ID too. After a sign-in that worked, that is harmless,
    because the old ID is no longer a session.
    """
    # Waits for a checkout that the old session is just starting, to move it too.
    await _lock_session(session, old_id)
    await session.execute(
        update(Checkout)
        .where(owned_by(old_id))
        .values(session_hash=hash_session_id(new_id), previous_session_hash=hash_session_id(old_id))
    )


async def adjust_stock(session: AsyncSession, product_id: str, delta: int, reason: str) -> None:
    """Add units to the stock, or remove available ones, and record why.

    This is the only way to change stock outside of reservations. Raise ValueError when fewer units
    are available than the delta removes. To adjust several products in one transaction, sort them
    by ID: see the order of the locks above.
    """
    await session.execute(LIMIT_WAITING)
    left = await session.scalar(
        update(Inventory)
        .where(Inventory.product_id == product_id, Inventory.available + delta >= 0)
        .values(available=Inventory.available + delta, version=Inventory.version + 1)
        .returning(Inventory.available)
    )
    if left is None:
        available = await _available(session, product_id)
        raise ValueError(f"cannot change the stock of {product_id} by {delta}: it has {available}")
    await session.execute(
        insert(StockAdjustment).values(product_id=product_id, delta=delta, reason=reason)
    )


async def _lock_session(session: AsyncSession, session_id: str) -> None:
    key = func.hashtextextended(hash_session_id(session_id), 0)
    await session.execute(select(func.pg_advisory_xact_lock(key)))


async def _close(
    session: AsyncSession, status: str, *conditions: ColumnElement[bool]
) -> tuple[int, dict[str, int]]:
    """End active checkouts. Return how many, and the units that they held of each product.

    A checkout ends only once: of two simultaneous attempts, the second finds no active one.
    """
    ended = await session.scalars(
        update(Checkout).where(ACTIVE, *conditions).values(status=status).returning(Checkout.id)
    )
    ids = ended.all()
    if not ids:
        return 0, {}
    rows = await session.execute(
        select(Hold.product_id, func.sum(Hold.quantity))
        .where(Hold.checkout_id.in_(ids))
        .group_by(Hold.product_id)
    )
    return len(ids), dict(rows.all())


async def _take(session: AsyncSession, product_id: str, quantity: int) -> bool:
    """Move units from available to reserved, if there are enough. One statement does both."""
    left = await session.scalar(
        update(Inventory)
        .where(Inventory.product_id == product_id, Inventory.available >= quantity)
        .values(
            available=Inventory.available - quantity,
            reserved=Inventory.reserved + quantity,
            version=Inventory.version + 1,
        )
        .returning(Inventory.available)
    )
    return left is not None


async def _take_naive(session: AsyncSession, product_id: str, quantity: int) -> bool:
    """WRONG ON PURPOSE, to show the bug: two buyers can read the same number and both write it.

    Only INVENTORY_MODE=naive uses it.
    """
    available = await _available(session, product_id)
    if available < quantity:
        return False
    await session.execute(
        update(Inventory)
        .where(Inventory.product_id == product_id)
        .values(
            available=available - quantity,
            reserved=Inventory.reserved + quantity,
            version=Inventory.version + 1,
        )
    )
    return True


async def _available(session: AsyncSession, product_id: str) -> int:
    available = await session.scalar(
        select(Inventory.available).where(Inventory.product_id == product_id)
    )
    return available or 0


async def _return(session: AsyncSession, product_id: str, quantity: int) -> None:
    await session.execute(
        update(Inventory)
        .where(Inventory.product_id == product_id)
        .values(
            available=Inventory.available + quantity,
            reserved=Inventory.reserved - quantity,
            version=Inventory.version + 1,
        )
    )


async def _return_all(session: AsyncSession, quantities: Mapping[str, int]) -> None:
    for product_id in sorted(quantities):
        await _return(session, product_id, quantities[product_id])
