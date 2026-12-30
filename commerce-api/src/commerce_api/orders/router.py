"""The endpoints that finish a checkout, with an order or without, and that read an order."""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response

from commerce_api.cart.router import CartsDep
from commerce_api.db import SessionDep
from commerce_api.errors import ApiError, ErrorResponse, error_doc
from commerce_api.inventory.router import busy_when_locked
from commerce_api.orders.queries import get_order
from commerce_api.orders.schemas import CheckoutRequest, OrderDetail, PlacedOrder
from commerce_api.orders.service import cancel_checkout, place_order
from commerce_api.sessions.router import REDIS_UNAVAILABLE, KnownVisitorDep, VisitorDep, not_stored

REPLAYED_HEADER = "Idempotency-Replayed"
CHECKOUT_NOT_FOUND = error_doc(
    HTTPStatus.NOT_FOUND, "checkout_not_found", "No checkout has this id"
)

router = APIRouter(
    prefix="/checkout",
    tags=["checkout"],
    dependencies=[Depends(not_stored)],
    responses=REDIS_UNAVAILABLE | CHECKOUT_NOT_FOUND,
)
orders_router = APIRouter(
    prefix="/orders",
    tags=["orders"],
    dependencies=[Depends(not_stored)],
    responses=REDIS_UNAVAILABLE,
)


@router.post(
    "",
    status_code=HTTPStatus.CREATED,
    responses=error_doc(
        HTTPStatus.BAD_REQUEST, "idempotency_key_missing", "Send the header Idempotency-Key"
    )
    | error_doc(HTTPStatus.PAYMENT_REQUIRED, "payment_declined", "The card was declined.")
    | {
        HTTPStatus.CONFLICT.value: {
            "model": ErrorResponse,
            "description": "checkout_not_active: start a new checkout; or checkout_in_progress:"
            " repeat the request after Retry-After seconds",
        },
        HTTPStatus.SERVICE_UNAVAILABLE.value: {
            "model": ErrorResponse,
            "description": "payment_unavailable, checkout_busy or redis_unavailable: repeat the"
            " request with the same key",
        },
    }
    | error_doc(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "idempotency_key_reused",
        "This Idempotency-Key was used with another request; use a new one",
    )
    | error_doc(
        HTTPStatus.GATEWAY_TIMEOUT,
        "payment_timeout",
        "The payment provider took too long; try again with the same Idempotency-Key",
    ),
)
async def checkout(
    request: Request,
    body: CheckoutRequest,
    visitor: VisitorDep,
    carts: CartsDep,
    response: Response,
    idempotency_key: Annotated[
        str,
        Header(
            max_length=255,
            description="Required. A new UUID per payment attempt; every retry sends it again",
        ),
    ] = "",
) -> PlacedOrder:
    """Pay for the items on hold, order them and take them out of the cart.

    After payment_declined, the items stay on hold: try another card with a new key.

    A repeated request with the same key gets the first answer again, with the header
    Idempotency-Replayed.
    """
    if not idempotency_key.strip():
        raise ApiError(
            HTTPStatus.BAD_REQUEST, "idempotency_key_missing", "Send the header Idempotency-Key"
        )
    state = request.app.state
    with busy_when_locked():
        answer = await place_order(
            state.sessions, state.payments, carts, visitor, idempotency_key, body
        )
    headers = {REPLAYED_HEADER: "true"} if answer.replayed else {}
    if answer.status != HTTPStatus.CREATED:
        error = answer.body["error"]
        raise ApiError(HTTPStatus(answer.status), error["code"], error["message"], headers=headers)
    response.headers.update(headers)
    return PlacedOrder.model_validate(answer.body)


@router.post(
    "/{checkout_id}/cancel",
    status_code=HTTPStatus.NO_CONTENT,
    responses=error_doc(
        HTTPStatus.CONFLICT, "checkout_completed", "This checkout already has an order"
    )
    | error_doc(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "invalid_request",
        "checkout_id: Input should be a UUID",
    ),
)
async def cancel(checkout_id: UUID, visitor: VisitorDep, session: SessionDep) -> None:
    """Release the holds of a checkout. Repeating it, or canceling an expired one, is no error."""
    with busy_when_locked():
        async with session.begin():
            await cancel_checkout(session, checkout_id, visitor.id)


@orders_router.get(
    "/{order_id}",
    responses=error_doc(HTTPStatus.NOT_FOUND, "order_not_found", "No order has this id")
    | error_doc(
        HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_request", "order_id: Input should be a UUID"
    ),
)
async def read_order(order_id: UUID, known: KnownVisitorDep, session: SessionDep) -> OrderDetail:
    """Return an order to the session that placed it, also after a sign-in. Others get 404."""
    # Not VisitorDep: a visitor without a session has no orders, so none is started.
    order = None if known is None else await get_order(session, order_id, known.id)
    if order is None:
        raise ApiError(HTTPStatus.NOT_FOUND, "order_not_found", "No order has this id")
    return order
