"""The endpoint that starts a checkout, and the hook that keeps it at sign-in."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from decimal import Decimal
from http import HTTPStatus

from fastapi import APIRouter, Depends, FastAPI, Request
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from commerce_api.cart.queries import price_cart
from commerce_api.cart.router import CartsDep
from commerce_api.db import SessionDep
from commerce_api.errors import ApiError, error_doc
from commerce_api.inventory.holds import OutOfStockError, ShortItem, move_checkouts, reserve
from commerce_api.inventory.rate_limit import seconds_to_wait
from commerce_api.inventory.schemas import CheckoutConflict, CheckoutHolds, HeldItem
from commerce_api.sessions.router import REDIS_UNAVAILABLE, SettingsDep, VisitorDep, not_stored
from commerce_api.sessions.store import add_rotation_hook

LOCK_NOT_AVAILABLE = "55P03"  # What Postgres answers when the lock_timeout ends.

router = APIRouter(
    prefix="/checkout",
    tags=["checkout"],
    dependencies=[Depends(not_stored)],
    responses=REDIS_UNAVAILABLE,
)


def add_checkout_hook(app: FastAPI) -> None:
    """Move the checkouts to the new session ID in every sign-in."""

    async def on_session_rotated(old_id: str, new_id: str) -> None:
        sessions: async_sessionmaker[AsyncSession] = app.state.sessions
        async with sessions.begin() as session:
            await move_checkouts(session, old_id, new_id)

    add_rotation_hook(app, on_session_rotated)


@contextmanager
def busy_when_locked() -> Iterator[None]:
    """Answer 503 when a statement waited too long for a lock; see LIMIT_WAITING."""
    try:
        yield
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) != LOCK_NOT_AVAILABLE:
            raise
        raise ApiError(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "checkout_busy",
            "Many shoppers want the same product; try again",
            headers={"Retry-After": "1"},
        ) from error


def _conflict(code: str, message: str, short_items: list[ShortItem]) -> ApiError:
    fields = {"short_items": [asdict(item) for item in short_items]}
    return ApiError(HTTPStatus.CONFLICT, code, message, fields=fields)


def _out_of_stock(short_items: list[ShortItem]) -> ApiError:
    return _conflict("out_of_stock", "There is not enough stock of some items", short_items)


@router.post(
    "/holds",
    status_code=HTTPStatus.CREATED,
    responses={
        HTTPStatus.CONFLICT.value: {
            "model": CheckoutConflict,
            "description": "cart_empty or out_of_stock; nothing new is held",
        }
    }
    | error_doc(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "quantity_limit",
        "You can have at most 5 of one product",
    )
    | error_doc(
        HTTPStatus.TOO_MANY_REQUESTS, "rate_limited", "Too many checkouts; try again in 42 seconds"
    ),
)
async def start_checkout(
    request: Request,
    visitor: VisitorDep,
    carts: CartsDep,
    session: SessionDep,
    settings: SettingsDep,
) -> CheckoutHolds:
    """Hold the stock and the prices of the cart for a limited time.

    A new checkout releases the holds of the last one. If it fails, those stay.
    """
    wait = await seconds_to_wait(
        request.app.state.redis, visitor.id, settings.checkout_holds_per_minute
    )
    if wait:
        raise ApiError(
            HTTPStatus.TOO_MANY_REQUESTS,
            "rate_limited",
            f"Too many checkouts; try again in {wait} seconds",
            headers={"Retry-After": str(wait)},
        )
    quantities = await carts.read(visitor.id)
    try:
        with busy_when_locked():
            async with session.begin():
                cart = await price_cart(session, quantities, visitor.id)
                if not cart.items and not cart.sold_out_items:
                    raise _conflict("cart_empty", "The cart is empty", [])
                if not cart.items:
                    raise _out_of_stock(
                        [
                            ShortItem(item.product_id, item.quantity, 0)
                            for item in cart.sold_out_items
                        ]
                    )
                most = settings.max_units_per_product
                # A cart can be older than the limit.
                if any(item.quantity > most for item in cart.items):
                    raise ApiError(
                        HTTPStatus.UNPROCESSABLE_ENTITY,
                        "quantity_limit",
                        f"You can have at most {most} of one product",
                    )
                reservation = await reserve(
                    session,
                    visitor.id,
                    {item.product_id: item.quantity for item in cart.items},
                    ttl_seconds=settings.hold_ttl,
                    mode=settings.inventory_mode,
                )
    except OutOfStockError as error:
        raise _out_of_stock(error.short_items) from error
    # With the prices of the holds: the catalog can change after the cart was read.
    prices = reservation.unit_prices
    items = [
        HeldItem(
            product_id=item.product_id,
            title=item.title,
            quantity=item.quantity,
            unit_price=prices[item.product_id],
            line_total=prices[item.product_id] * item.quantity,
        )
        for item in cart.items
    ]
    return CheckoutHolds(
        checkout_id=reservation.checkout_id,
        expires_at=reservation.expires_at,
        items=items,
        sold_out_items=cart.sold_out_items,
        total=sum((item.line_total for item in items), Decimal("0.00")),
    )
