"""Tasks that run again and again next to the requests."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

logger = logging.getLogger(__name__)


@asynccontextmanager
async def repeating(
    job: Callable[[], Awaitable[None]], interval_seconds: float, failure: str
) -> AsyncIterator[None]:
    """Run the job in the background, first after one interval; log `failure` when it raises."""

    async def run() -> None:
        while True:
            await asyncio.sleep(interval_seconds)
            try:
                await job()
            except Exception:  # Whatever the cause, the next round tries again.
                logger.exception(failure)

    task = asyncio.create_task(run())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
