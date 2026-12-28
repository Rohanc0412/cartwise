"""Endpoints of the cart, and the hook that keeps it at sign-in."""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from commerce_api.cart.queries import get_available, price_cart
from commerce_api.cart.schemas import Cart, CartChange, ItemUpdate, NewItem
from commerce_api.cart.store import CartStore, Stored
from commerce_api.catalog.router import PRODUCT_NOT_FOUND, ProductId, product_not_found
from commerce_api.db import SessionDep
from commerce_api.errors import ApiError, error_doc
from commerce_api.sessions.router import REDIS_UNAVAILABLE, SettingsDep, VisitorDep, not_stored
from commerce_api.sessions.store import add_rotation_hook
from commerce_api.settings import Settings

SOLD_OUT = (HTTPStatus.CONFLICT, "sold_out", "This product is sold out")
NOT_IN_CART = (HTTPStatus.NOT_FOUND, "cart_item_not_found", "This product is not in the cart")
INVALID_REQUEST = error_doc(
    HTTPStatus.UNPROCESSABLE_ENTITY,
    "invalid_request",
    "quantity: Input should be greater than or equal to 1",
)

router = APIRouter(
    prefix="/cart",
    tags=["cart"],
    dependencies=[Depends(not_stored)],
    responses=REDIS_UNAVAILABLE,
)


def get_carts(request: Request) -> CartStore:
    carts: CartStore = request.app.state.carts
    return carts


type CartsDep = Annotated[CartStore, Depends(get_carts)]


def add_cart_hook(app: FastAPI) -> None:
    """Move the cart to the new session ID in every sign-in."""

    async def on_session_rotated(old_id: str, new_id: str) -> None:
        carts: CartStore = app.state.carts
        sessions: async_sessionmaker[AsyncSession] = app.state.sessions
        settings: Settings = app.state.settings
        most = settings.max_units_per_product
        quantities = await carts.read(old_id)
        limits: dict[str, int] = {}
        if quantities:
            async with sessions() as session:
                available = await get_available(session, quantities, old_id)
            # Sold-out items stay in the cart. Products that left the catalog do not.
            limits = {
                product: min(available[product] or most, most) if product in available else 0
                for product in quantities
            }
        await carts.merge(old_id, new_id, limits, default_limit=most)

    add_rotation_hook(app, on_session_rotated)


async def _available(session: AsyncSession, product_id: str, session_id: str) -> int:
    """Return the stock. Raise ApiError when the product does not exist or is sold out."""
    available = (await get_available(session, [product_id], session_id)).get(product_id)
    if available is None:
        raise product_not_found(product_id)
    if available <= 0:
        raise ApiError(*SOLD_OUT)
    return available


async def _change(
    session: AsyncSession,
    session_id: str,
    quantities: dict[str, int],
    product_id: str,
    stored: Stored,
    available: int,
    most: int,
) -> CartChange:
    message = None
    if stored.quantity < stored.wanted:
        message = (
            f"Only {available} {'is' if available == 1 else 'are'} available,"
            f" so your cart has {stored.quantity}."
            if available < most
            else f"You can have at most {most} of one product."
        )
    return CartChange(
        product_id=product_id,
        quantity=stored.quantity,
        message=message,
        cart=await price_cart(session, quantities, session_id),
    )


@router.get("")
async def get_cart(visitor: VisitorDep, carts: CartsDep, session: SessionDep) -> Cart:
    """Return the cart with the current prices and stock."""
    return await price_cart(session, await carts.read(visitor.id), visitor.id)


@router.post("/items", responses=PRODUCT_NOT_FOUND | error_doc(*SOLD_OUT) | INVALID_REQUEST)
async def add_item(
    body: NewItem,
    visitor: VisitorDep,
    carts: CartsDep,
    session: SessionDep,
    settings: SettingsDep,
) -> CartChange:
    """Add a product, or more of a product that is in the cart already."""
    most = settings.max_units_per_product
    available = await _available(session, body.product_id, visitor.id)
    stored = await carts.add(visitor.id, body.product_id, body.quantity, min(available, most))
    quantities = await carts.read(visitor.id)
    return await _change(session, visitor.id, quantities, body.product_id, stored, available, most)


@router.patch(
    "/items/{product_id}",
    responses=error_doc(*NOT_IN_CART) | error_doc(*SOLD_OUT) | INVALID_REQUEST,
)
async def update_item(
    product_id: ProductId,
    body: ItemUpdate,
    visitor: VisitorDep,
    carts: CartsDep,
    session: SessionDep,
    settings: SettingsDep,
) -> CartChange:
    """Replace the quantity of an item."""
    most = settings.max_units_per_product
    available = await _available(session, product_id, visitor.id)
    stored = await carts.update(visitor.id, product_id, body.quantity, min(available, most))
    if stored is None:
        raise ApiError(*NOT_IN_CART)
    quantities = await carts.read(visitor.id)
    return await _change(session, visitor.id, quantities, product_id, stored, available, most)


@router.delete("/items/{product_id}", responses=INVALID_REQUEST)
async def remove_item(
    product_id: ProductId, visitor: VisitorDep, carts: CartsDep, session: SessionDep
) -> Cart:
    """Remove an item. It is no error when the item is not in the cart."""
    await carts.remove(visitor.id, product_id)
    return await price_cart(session, await carts.read(visitor.id), visitor.id)
