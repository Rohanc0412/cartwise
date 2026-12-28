"""The idempotency keys of POST /checkout: one request works on a key, the others get its answer.

See "Idempotency-key contract" in docs/decisions/0001. The functions work in the transaction of the
caller. Locks are taken in this order: the key, then the checkout.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import timedelta
from http import HTTPStatus
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from commerce_api.errors import ApiError
from commerce_api.models import IdempotencyKey

LEASE = timedelta(seconds=60)
RETENTION = timedelta(hours=24)
IN_PROGRESS = IdempotencyKey.status == "in_progress"


@dataclass(frozen=True)
class Answer:
    """A final answer; every request with the key gets the same."""

    status: int
    body: dict[str, Any]
    replayed: bool = False


@dataclass(frozen=True)
class Claim:
    """The right of one request to work on a key, until another one takes over."""

    key_id: int
    owner: UUID
    payment_id: UUID | None = None  # Set when this request continues the work of another one.


def in_progress_error() -> ApiError:
    return ApiError(
        HTTPStatus.CONFLICT,
        "checkout_in_progress",
        "The first request with this key is still in progress; try again",
        headers={"Retry-After": "1"},
    )


def hash_request(request: BaseModel) -> str:
    text = json.dumps(request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


async def claim_key(
    session: AsyncSession, checkout_id: UUID, key: str, request_hash: str
) -> Claim | Answer:
    """Claim a key, or return its stored answer. Raise ApiError when neither is possible.

    The caller must have checked that the checkout belongs to the session.
    """
    owner = uuid4()
    key_id = await session.scalar(
        insert(IdempotencyKey)
        .values(
            checkout_id=checkout_id,
            key=key,
            request_hash=request_hash,
            status="in_progress",
            lease_owner=owner,
            lease_expires_at=func.now() + LEASE,
        )
        .on_conflict_do_nothing(index_elements=["checkout_id", "key"])
        .returning(IdempotencyKey.id)
    )
    if key_id is not None:
        return Claim(key_id, owner)

    found = (
        await session.execute(
            select(IdempotencyKey, IdempotencyKey.lease_expires_at <= func.now())
            .where(IdempotencyKey.checkout_id == checkout_id, IdempotencyKey.key == key)
            .with_for_update()
        )
    ).one_or_none()
    if found is None:  # Its 24 hours ended just now.
        raise in_progress_error()
    stored, abandoned = found
    if stored.request_hash != request_hash:
        raise ApiError(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "idempotency_key_reused",
            "This Idempotency-Key was used with another request; use a new one",
        )
    if stored.response_code is not None and stored.response_body is not None:
        return Answer(stored.response_code, stored.response_body, replayed=True)
    if not abandoned:
        raise in_progress_error()
    await session.execute(
        update(IdempotencyKey)
        .where(IdempotencyKey.id == stored.id)
        .values(lease_owner=owner, lease_expires_at=func.now() + LEASE)
    )
    return Claim(stored.id, owner, stored.payment_id)


async def lock_claim(session: AsyncSession, claim: Claim) -> None:
    """Keep others from the key until the transaction ends. Raise ApiError after a takeover."""
    owned = await session.scalar(select(IdempotencyKey.id).where(_owned(claim)).with_for_update())
    if owned is None:
        raise in_progress_error()


async def store_answer(
    session: AsyncSession, claim: Claim, status: HTTPStatus, body: dict[str, Any]
) -> Answer:
    """Finish the key. Raise ApiError when another request took over."""
    stored = await session.scalar(
        update(IdempotencyKey)
        .where(_owned(claim))
        .values(
            status="completed",
            response_code=status.value,
            response_body=body,
            completed_at=func.now(),
        )
        .returning(IdempotencyKey.id)
    )
    if stored is None:
        raise in_progress_error()
    return Answer(status.value, body)


async def end_lease(session: AsyncSession, claim: Claim) -> None:
    """Let the next request with the key continue at once."""
    await session.execute(
        update(IdempotencyKey).where(_owned(claim)).values(lease_expires_at=func.now())
    )


async def delete_old_keys(session: AsyncSession) -> None:
    """Delete the keys whose answer is older than RETENTION, never those in progress."""
    await session.execute(
        delete(IdempotencyKey).where(IdempotencyKey.completed_at < func.now() - RETENTION)
    )


def _owned(claim: Claim) -> Any:  # noqa: ANN401
    return (
        (IdempotencyKey.id == claim.key_id)
        & (IdempotencyKey.lease_owner == claim.owner)
        & IN_PROGRESS
    )
