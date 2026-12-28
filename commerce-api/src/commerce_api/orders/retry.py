"""Captures and voids: right after an order, and again in the background until they succeed.

"The payment retry job" of docs/decisions/0001.
"""

import asyncio
import logging
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from http import HTTPStatus
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from commerce_api.background import repeating
from commerce_api.errors import ApiError
from commerce_api.models import Checkout, IdempotencyKey, Order, Payment
from commerce_api.orders.idempotency import IN_PROGRESS, Claim, store_answer
from commerce_api.payments.provider import PaymentProvider, PaymentRefusedError

logger = logging.getLogger(__name__)

type Sessions = async_sessionmaker[AsyncSession]

CALL_SECONDS = 5
# Longer than a call, so that two instances rarely repeat the same one; it would be harmless.
RETRY_AFTER = timedelta(seconds=60)
CLOSE_BATCH = 100


@dataclass(frozen=True)
class DuePayment:
    id: UUID
    checkout_id: UUID
    status: str
    amount: Decimal
    reference: str | None


def not_active_error() -> ApiError:
    return ApiError(
        HTTPStatus.CONFLICT,
        "checkout_not_active",
        "The items are no longer on hold: the checkout expired, was canceled or replaced, or was"
        " already completed. You are not charged; start a new checkout",
    )


def error_body(error: ApiError) -> dict[str, object]:
    return {"error": {"code": error.code, "message": error.message}}


async def set_void_due(session: AsyncSession, payment_id: UUID, reference: str | None) -> None:
    await session.execute(
        update(Payment)
        .where(Payment.id == payment_id, Payment.status == "pending")
        .values(status="void_due", reference=reference, next_attempt_at=func.now())
    )


async def capture(
    sessions: Sessions,
    provider: PaymentProvider,
    payment_id: UUID,
    checkout_id: UUID,
    reference: str,
) -> None:
    """Take the money for an order. Log every failure: the order exists, and the job tries again."""
    fields = {"payment_id": str(payment_id), "checkout_id": str(checkout_id)}
    try:
        try:
            async with asyncio.timeout(CALL_SECONDS):
                await provider.capture(payment_id, reference)
        except PaymentRefusedError:
            logger.exception("a capture is refused for good; someone must look", extra=fields)
            async with sessions.begin() as session:
                await _finish(session, payment_id, "capture_due", "capture_failed")
                await session.execute(
                    update(Order)
                    .where(Order.checkout_id == checkout_id)
                    .values(status="payment_failed")
                )
        else:
            async with sessions.begin() as session:
                await _finish(session, payment_id, "capture_due", "captured")
    except Exception as error:
        logger.warning("could not capture a payment", extra={**fields, "cause": repr(error)})


async def retry_payments(sessions: Sessions, provider: PaymentProvider) -> None:
    """Do the captures and voids that are due. Several instances can run it at once."""
    while await _close_abandoned(sessions) == CLOSE_BATCH:
        pass
    # A payment that fails is due again only after RETRY_AFTER, so this ends.
    while payment := await _take_due(sessions):
        if payment.status == "capture_due":
            await capture(
                sessions, provider, payment.id, payment.checkout_id, payment.reference or ""
            )
        else:
            await _void(sessions, provider, payment)


def retrying(
    sessions: Sessions, provider: PaymentProvider, interval_seconds: float
) -> AbstractAsyncContextManager[None]:
    return repeating(
        lambda: retry_payments(sessions, provider),
        interval_seconds,
        "could not retry the payments",
    )


async def _void(sessions: Sessions, provider: PaymentProvider, payment: DuePayment) -> None:
    try:
        async with asyncio.timeout(CALL_SECONDS):
            await provider.void(payment.id, payment.amount, payment.reference)
        async with sessions.begin() as session:
            await _finish(session, payment.id, "void_due", "voided")
    except Exception as error:
        logger.warning(
            "could not void a payment",
            extra={"payment_id": str(payment.id), "cause": repr(error)},
        )


async def _finish(session: AsyncSession, payment_id: UUID, before: str, after: str) -> None:
    await session.execute(
        update(Payment)
        .where(Payment.id == payment_id, Payment.status == before)
        .values(status=after, next_attempt_at=None)
    )


async def _close_abandoned(sessions: Sessions) -> int:
    """Answer the keys that nobody works on and whose checkout ended, so that no retry continues."""
    error = not_active_error()
    async with sessions.begin() as session:
        rows = await session.execute(
            select(IdempotencyKey.id, IdempotencyKey.lease_owner, IdempotencyKey.payment_id)
            .join(Checkout, Checkout.id == IdempotencyKey.checkout_id)
            .where(
                IN_PROGRESS,
                IdempotencyKey.lease_expires_at <= func.now(),
                or_(Checkout.status != "created", Checkout.expires_at <= func.now()),
            )
            .limit(CLOSE_BATCH)
            .with_for_update(of=IdempotencyKey, skip_locked=True)
        )
        keys = rows.all()
        for key_id, owner, payment_id in keys:
            await store_answer(session, Claim(key_id, owner), error.status, error_body(error))
            if payment_id is not None:
                await set_void_due(session, payment_id, None)
    return len(keys)


async def _take_due(sessions: Sessions) -> DuePayment | None:
    """Return a payment that is due, and make it due again later in case this attempt fails."""
    async with sessions.begin() as session:
        payment_id = await session.scalar(
            select(Payment.id)
            .where(
                Payment.status.in_(("capture_due", "void_due")),
                Payment.next_attempt_at <= func.now(),
            )
            .order_by(Payment.next_attempt_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if payment_id is None:
            return None
        taken = await session.execute(
            update(Payment)
            .where(Payment.id == payment_id)
            .values(next_attempt_at=func.now() + RETRY_AFTER)
            .returning(
                Payment.id, Payment.checkout_id, Payment.status, Payment.amount, Payment.reference
            )
        )
        return DuePayment(*taken.one())
