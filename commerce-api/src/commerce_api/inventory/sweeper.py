"""The background task that returns the stock of expired checkouts."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from commerce_api.inventory.holds import EXPIRE_BATCH, release_expired

logger = logging.getLogger(__name__)

type Begin = Callable[[], AbstractAsyncContextManager[AsyncSession]]


async def _sweep(begin: Begin) -> None:
    count = EXPIRE_BATCH
    while count == EXPIRE_BATCH:
        async with begin() as session:
            count = await release_expired(session)
        if count:
            logger.info("released expired checkouts", extra={"count": count})


async def _sweep_forever(begin: Begin, interval_seconds: float) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await _sweep(begin)
        except Exception:  # Whatever the cause, the next round tries again.
            logger.exception("could not release expired checkouts")


@asynccontextmanager
async def sweeping(begin: Begin, interval_seconds: float) -> AsyncIterator[None]:
    """Sweep in the background; begin opens a transaction. Every instance of the API can run it."""
    task = asyncio.create_task(_sweep_forever(begin, interval_seconds))
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
