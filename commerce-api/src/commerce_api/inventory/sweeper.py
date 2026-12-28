"""The background task that returns the stock of expired checkouts and deletes old keys."""

import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from sqlalchemy.ext.asyncio import AsyncSession

from commerce_api.background import repeating
from commerce_api.inventory.holds import EXPIRE_BATCH, release_expired
from commerce_api.orders.idempotency import delete_old_keys

logger = logging.getLogger(__name__)

type Begin = Callable[[], AbstractAsyncContextManager[AsyncSession]]


async def _sweep(begin: Begin) -> None:
    count = EXPIRE_BATCH
    while count == EXPIRE_BATCH:
        async with begin() as session:
            count = await release_expired(session)
        if count:
            logger.info("released expired checkouts", extra={"count": count})
    async with begin() as session:
        await delete_old_keys(session)


def sweeping(begin: Begin, interval_seconds: float) -> AbstractAsyncContextManager[None]:
    """Sweep in the background; begin opens a transaction. Every instance of the API can run it."""
    return repeating(lambda: _sweep(begin), interval_seconds, "could not sweep the checkouts")
