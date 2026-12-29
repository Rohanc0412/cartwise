"""Publishes the events of the outbox to Redpanda at least once: "the publisher" of
docs/decisions/0001.

A message has the order id as its key, and is a JSON object with event_id, type, created_at and
payload. An event can arrive twice, so consumers must ignore an event_id they have already seen.
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta

from aiokafka import AIOKafkaProducer
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from commerce_api.models import OutboxEvent

logger = logging.getLogger(__name__)

TOPIC = "orders"
BATCH = 100
REQUEST_SECONDS = 10
# Longer than the client itself waits for the topic and for the answer.
BATCH_SECONDS = 30
CLOSE_SECONDS = 5
MAX_DELAY_SECONDS = 30
DELETE_BATCH = 1000
# Rarely, because it reads the whole table: published_at has no index.
DELETE_EVERY_SECONDS = 3600


@dataclass(frozen=True)
class Result:
    delivered: int
    failed: int


class Publisher:
    """Sends events with one connection to Redpanda, which it opens for the first event."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], servers: str) -> None:
        self._sessions = sessions
        self._servers = servers
        self._producer: AIOKafkaProducer | None = None

    async def publish_batch(self) -> Result:
        """Send the oldest events. Several instances can do it at once; each takes other events.

        The rows stay locked until they are marked. If this process stops before that, Postgres
        unlocks them unmarked, and the next publisher sends them again.
        """
        async with self._sessions.begin() as session:
            rows = await session.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.published_at.is_(None))
                .order_by(OutboxEvent.id)
                .limit(BATCH)
                .with_for_update(skip_locked=True)
            )
            events = rows.all()
            if not events:
                return Result(0, 0)
            async with asyncio.timeout(BATCH_SECONDS):
                producer = await self._connect()
                errors = await asyncio.gather(*(_send(producer, event) for event in events))
            failed = [
                (event, error)
                for event, error in zip(events, errors, strict=True)
                if error is not None
            ]
            delivered = [
                event.id for event, error in zip(events, errors, strict=True) if error is None
            ]
            if delivered:
                await session.execute(
                    update(OutboxEvent)
                    .where(OutboxEvent.id.in_(delivered))
                    .values(published_at=func.clock_timestamp())
                )
        if failed:
            event, error = failed[0]
            logger.warning(
                "could not publish some events",
                extra={
                    "count": len(failed),
                    "first_event_id": str(event.event_id),
                    "cause": repr(error),
                },
            )
        return Result(len(delivered), len(failed))

    async def delete_published(self, retention: timedelta) -> int:
        """Delete one batch of the events that were published longer ago; return their number."""
        # published_at of an unpublished event is NULL, which is never less than a time.
        old = (
            select(OutboxEvent.id)
            .where(OutboxEvent.published_at < func.now() - retention)
            .limit(DELETE_BATCH)
            .with_for_update(skip_locked=True)
        )
        async with self._sessions.begin() as session:
            deleted = await session.scalars(
                delete(OutboxEvent).where(OutboxEvent.id.in_(old)).returning(OutboxEvent.id)
            )
            return len(deleted.all())

    async def close(self) -> None:
        if self._producer is None:
            return
        try:
            # Without a limit, it waits for a broker that does not answer.
            async with asyncio.timeout(CLOSE_SECONDS):
                await self._producer.stop()
        except Exception as error:  # The events are not marked, so nothing is lost.
            logger.warning("could not close the producer", extra={"cause": repr(error)})

    async def _connect(self) -> AIOKafkaProducer:
        if self._producer is None:
            producer = AIOKafkaProducer(
                bootstrap_servers=self._servers,
                acks="all",
                request_timeout_ms=REQUEST_SECONDS * 1000,
            )
            try:
                await producer.start()
            except BaseException:  # Also when the API stops.
                await producer.stop()
                raise
            self._producer = producer
        return self._producer


def next_delay(delay: float, interval: float, result: Result | None) -> float:
    """Return the seconds until the next batch; the result is None after an error."""
    if result is None or (result.failed and not result.delivered):
        return max(interval, min(delay * 2, MAX_DELAY_SECONDS))
    if result.delivered + result.failed == BATCH:
        return 0
    return interval


@asynccontextmanager
async def publishing(
    sessions: async_sessionmaker[AsyncSession],
    servers: str,
    interval_seconds: float,
    retention: timedelta,
) -> AsyncIterator[None]:
    """Publish in the background, first after one interval, and less often while it fails.

    Every hour, also delete the events that were published longer ago than the retention.
    """
    publisher = Publisher(sessions, servers)

    async def run() -> None:
        delay = interval_seconds
        next_delete = time.monotonic()
        while True:
            await asyncio.sleep(delay)
            result = None
            try:
                result = await publisher.publish_batch()
            except Exception:  # Whatever the cause, the next round tries again.
                logger.exception("could not publish the events")
            delay = next_delay(delay, interval_seconds, result)
            if time.monotonic() < next_delete:
                continue
            try:
                # One batch per round, so that new events do not wait for a long cleanup.
                if await publisher.delete_published(retention) < DELETE_BATCH:
                    next_delete = time.monotonic() + DELETE_EVERY_SECONDS
            except Exception:
                logger.exception("could not delete old events")

    task = asyncio.create_task(run())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await publisher.close()


async def _send(producer: AIOKafkaProducer, event: OutboxEvent) -> Exception | None:
    """Return the error, so that one event that cannot be sent does not stop the others."""
    message = {
        "event_id": str(event.event_id),
        "type": event.type,
        "created_at": event.created_at.isoformat(),
        "payload": event.payload,
    }
    try:
        await producer.send_and_wait(
            TOPIC,
            json.dumps(message, ensure_ascii=False).encode(),
            key=str(event.payload["order_id"]).encode(),
        )
    except Exception as error:
        return error
    return None
