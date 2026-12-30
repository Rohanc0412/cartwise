"""Turns the holds of a checkout into an order exactly once; see "Checkout" in docs/decisions/0001.

1. Claim the idempotency key and record a payment.
2. Authorize the payment, without an open transaction.
3. In one transaction, confirm the holds and store the order, its event and the answer.
4. Take the ordered units out of the cart, and capture the payment.
"""

import asyncio
import logging
from dataclasses import dataclass
from decimal import Decimal
from http import HTTPStatus
from uuid import UUID, uuid4

from redis.exceptions import RedisError
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from commerce_api.cart.store import CartStore
from commerce_api.catalog.queries import FIRST_IMAGE
from commerce_api.errors import ApiError
from commerce_api.inventory.holds import ACTIVE, LIMIT_WAITING, confirm, owned_by, release
from commerce_api.models import (
    Checkout,
    Hold,
    IdempotencyKey,
    Order,
    OrderItem,
    OutboxEvent,
    Payment,
    Product,
)
from commerce_api.orders.idempotency import (
    Answer,
    Claim,
    claim_key,
    end_lease,
    hash_request,
    lock_claim,
    store_answer,
)
from commerce_api.orders.retry import (
    RETRY_AFTER,
    capture,
    error_body,
    not_active_error,
    set_void_due,
)
from commerce_api.orders.schemas import CheckoutRequest, PlacedOrder
from commerce_api.payments.provider import (
    PaymentDeclinedError,
    PaymentError,
    PaymentProvider,
)
from commerce_api.sessions.store import VisitorSession, hash_session_id

logger = logging.getLogger(__name__)

# Shorter than the lease of the key.
AUTHORIZE_SECONDS: float = 10


@dataclass(frozen=True)
class Attempt:
    """The payment that a request with a claimed key works on."""

    claim: Claim
    payment_id: UUID
    amount: Decimal


class _NotActiveError(Exception):
    """The holds do not belong to the checkout any more. Rolls back the order."""


def checkout_not_found() -> ApiError:
    return ApiError(HTTPStatus.NOT_FOUND, "checkout_not_found", "No checkout has this id")


async def place_order(
    sessions: async_sessionmaker[AsyncSession],
    payments: PaymentProvider,
    carts: CartStore,
    visitor: VisitorSession,
    key: str,
    request: CheckoutRequest,
) -> Answer:
    """Return the final answer for the key. Raise ApiError for one that a retry can change."""
    async with sessions.begin() as session:
        attempt = await _claim(session, visitor.id, key, request)
    if isinstance(attempt, Answer):
        # In case the first request stopped between the order and the cart.
        await _empty_cart(carts, visitor.id, attempt)
        return attempt
    try:
        answer, reference = await _pay_and_order(sessions, payments, visitor, attempt, request)
    except Exception:
        await _give_up(sessions, attempt.claim)
        raise
    await _empty_cart(carts, visitor.id, answer)
    if reference is not None:
        await capture(sessions, payments, attempt.payment_id, request.checkout_id, reference)
    return answer


async def cancel_checkout(session: AsyncSession, checkout_id: UUID, session_id: str) -> None:
    """Release the holds, if there are any. Raise ApiError when it has an order or is not found."""
    if await release(session, checkout_id, session_id):
        return
    status = await session.scalar(
        select(Checkout.status).where(Checkout.id == checkout_id, owned_by(session_id))
    )
    if status is None:
        raise checkout_not_found()
    if status == "confirmed":
        raise ApiError(
            HTTPStatus.CONFLICT, "checkout_completed", "This checkout already has an order"
        )


async def _claim(
    session: AsyncSession, session_id: str, key: str, request: CheckoutRequest
) -> Attempt | Answer:
    await session.execute(LIMIT_WAITING)
    checkout_id = request.checkout_id
    active = await session.scalar(
        select(ACTIVE & (Checkout.expires_at > func.now())).where(
            Checkout.id == checkout_id, owned_by(session_id)
        )
    )
    if active is None:
        raise checkout_not_found()
    claim = await claim_key(session, checkout_id, key, hash_request(request))
    if isinstance(claim, Answer):
        return claim
    # None without holds: a load of another catalog can delete them with their products.
    amount = await session.scalar(
        select(func.sum(Hold.unit_price * Hold.quantity)).where(Hold.checkout_id == checkout_id)
    )
    if not active or amount is None:
        if claim.payment_id is not None:
            await set_void_due(session, claim.payment_id, None)
        return await _store_error(session, claim, not_active_error())
    if claim.payment_id is not None:
        # The amount may not change: the provider knows the payment already.
        known = await session.execute(select(Payment.amount).where(Payment.id == claim.payment_id))
        return Attempt(claim, claim.payment_id, known.scalar_one())
    payment_id = uuid4()
    await session.execute(
        insert(Payment).values(
            id=payment_id, checkout_id=checkout_id, status="pending", amount=amount
        )
    )
    await session.execute(
        update(IdempotencyKey)
        .where(IdempotencyKey.id == claim.key_id)
        .values(payment_id=payment_id)
    )
    return Attempt(claim, payment_id, amount)


async def _pay_and_order(
    sessions: async_sessionmaker[AsyncSession],
    payments: PaymentProvider,
    visitor: VisitorSession,
    attempt: Attempt,
    request: CheckoutRequest,
) -> tuple[Answer, str | None]:
    """Return the answer, and the reference of the payment to capture if there is an order."""
    try:
        async with asyncio.timeout(AUTHORIZE_SECONDS):
            reference = await payments.authorize(
                attempt.payment_id, attempt.amount, request.payment_token
            )
    except PaymentDeclinedError as error:
        return await _decline(sessions, attempt, error), None
    except TimeoutError as error:
        raise ApiError(
            HTTPStatus.GATEWAY_TIMEOUT,
            "payment_timeout",
            "The payment provider took too long; try again with the same Idempotency-Key",
        ) from error
    except PaymentError as error:
        logger.warning(
            "could not authorize a payment",
            extra={"payment_id": str(attempt.payment_id), "cause": str(error)},
        )
        raise ApiError(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "payment_unavailable",
            "The payment provider does not work now; try again with the same Idempotency-Key",
        ) from error
    try:
        async with sessions.begin() as session:
            answer = await _store_order(session, visitor, attempt, request, reference)
    except _NotActiveError:
        async with sessions.begin() as session:
            answer = await _store_error(session, attempt.claim, not_active_error())
            await set_void_due(session, attempt.payment_id, reference)
        return answer, None
    return answer, reference


async def _decline(
    sessions: async_sessionmaker[AsyncSession],
    attempt: Attempt,
    error: PaymentDeclinedError,
) -> Answer:
    """Leave the checkout and its holds as they are, for a try with another card and a new key."""
    declined = ApiError(
        HTTPStatus.PAYMENT_REQUIRED,
        "payment_declined",
        f"{error} You are not charged. The items stay on hold until the checkout expires, so"
        " you can try another card",
    )
    async with sessions.begin() as session:
        answer = await _store_error(session, attempt.claim, declined)
        await session.execute(
            update(Payment).where(Payment.id == attempt.payment_id).values(status="declined")
        )
    return answer


async def _store_order(
    session: AsyncSession,
    visitor: VisitorSession,
    attempt: Attempt,
    request: CheckoutRequest,
    reference: str,
) -> Answer:
    checkout_id = request.checkout_id
    await session.execute(LIMIT_WAITING)
    await lock_claim(session, attempt.claim)
    if not await confirm(session, checkout_id, visitor.id):
        raise _NotActiveError
    rows = await session.execute(
        select(
            Hold.id,
            Hold.product_id,
            Product.title,
            FIRST_IMAGE.label("image_url"),
            Hold.unit_price,
            Hold.quantity,
        )
        .join(Product, Product.id == Hold.product_id)
        .where(Hold.checkout_id == checkout_id)
        .order_by(Product.title, Product.id)
    )
    holds = rows.all()
    total = sum((hold.unit_price * hold.quantity for hold in holds), Decimal("0.00"))
    # A load of another catalog can delete holds during the payment.
    if not holds or total != attempt.amount:
        raise _NotActiveError

    order_id = uuid4()
    shopper = visitor.data.shopper
    shopper_id = None if shopper is None else shopper.reviewer_id
    created_at = await session.scalar(
        insert(Order)
        .values(
            id=order_id,
            checkout_id=checkout_id,
            session_hash=hash_session_id(visitor.id),
            shopper_id=shopper_id,
            status="placed",
            total=total,
            shipping_address=request.shipping_address.model_dump(mode="json"),
            email=request.email,
        )
        .returning(Order.created_at)
    )
    await session.execute(
        insert(OrderItem),
        [
            {
                "order_id": order_id,
                "hold_id": hold.id,
                "product_id": hold.product_id,
                "title": hold.title,
                "image_url": hold.image_url,
                "unit_price": hold.unit_price,
                "quantity": hold.quantity,
            }
            for hold in holds
        ],
    )
    order = PlacedOrder.model_validate(
        {
            "order_id": order_id,
            "checkout_id": checkout_id,
            "status": "placed",
            "items": [
                {
                    "product_id": hold.product_id,
                    "title": hold.title,
                    "quantity": hold.quantity,
                    "unit_price": hold.unit_price,
                    "line_total": hold.unit_price * hold.quantity,
                }
                for hold in holds
            ],
            "total": total,
            "created_at": created_at,
        }
    ).model_dump(mode="json")
    # Without the address and the email: the consumers of the events do not need it.
    await session.execute(
        insert(OutboxEvent).values(
            event_id=uuid4(), type="order.placed", payload={**order, "shopper_id": shopper_id}
        )
    )
    await session.execute(
        update(Payment)
        .where(Payment.id == attempt.payment_id)
        .values(status="capture_due", reference=reference, next_attempt_at=func.now() + RETRY_AFTER)
    )
    return await store_answer(session, attempt.claim, HTTPStatus.CREATED, order)


async def _store_error(session: AsyncSession, claim: Claim, error: ApiError) -> Answer:
    return await store_answer(session, claim, error.status, error_body(error))


async def _empty_cart(carts: CartStore, session_id: str, answer: Answer) -> None:
    """Take the units of an order out of the cart. A failure is only logged: the order exists."""
    if answer.status != HTTPStatus.CREATED:
        return
    order = PlacedOrder.model_validate(answer.body)
    quantities = {item.product_id: item.quantity for item in order.items}
    try:
        await carts.take_out(session_id, str(order.order_id), quantities)
    except RedisError as error:
        logger.warning(
            "could not empty the cart",
            extra={"order_id": str(order.order_id), "cause": repr(error)},
        )


async def _give_up(sessions: async_sessionmaker[AsyncSession], claim: Claim) -> None:
    try:
        async with sessions.begin() as session:
            await end_lease(session, claim)
    except Exception as error:  # Then the lease ends by itself.
        logger.warning("could not end the lease of a key", extra={"cause": repr(error)})
