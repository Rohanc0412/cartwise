"""Print the events that a topic has now, one per line, and stop; for debugging.

A line has partition:offset, the time, the key and the value. It reads without a consumer group, so
it never takes events away from a real consumer.
"""

import argparse
import asyncio
import io
import sys
from datetime import UTC, datetime

from aiokafka import AIOKafkaConsumer
from aiokafka.errors import KafkaConnectionError
from commerce_api.settings import Settings


def _text(content: bytes | None) -> str:
    return "-" if content is None else content.decode(errors="replace")


async def consume(servers: str, topic: str) -> int:
    """Return the exit code: 1 when the topic does not exist."""
    # First look at all topics, because asking for one topic by its name would create it.
    async with AIOKafkaConsumer(bootstrap_servers=servers) as consumer:
        topics = await consumer.topics()
    if topic not in topics:
        print(f"There is no topic {topic}; topics: {', '.join(sorted(topics)) or 'none'}")
        return 1
    async with AIOKafkaConsumer(
        topic, bootstrap_servers=servers, auto_offset_reset="earliest"
    ) as consumer:
        ends = await consumer.end_offsets(consumer.assignment())
        count = 0
        while waiting := [p for p, end in ends.items() if await consumer.position(p) < end]:
            for records in (await consumer.getmany(*waiting, timeout_ms=1000)).values():
                for record in records:
                    time = datetime.fromtimestamp(record.timestamp / 1000, UTC)
                    print(
                        f"{record.partition}:{record.offset} {time:%Y-%m-%dT%H:%M:%SZ}"
                        f" {_text(record.key)} {_text(record.value)}"
                    )
                    count += 1
    print(f"{count} events in {topic}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Print the events of a topic.")
    parser.add_argument("topic", help="for example: orders")
    topic: str = parser.parse_args().topic
    if isinstance(sys.stdout, io.TextIOWrapper):  # Titles have characters that cp1252 lacks.
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        return asyncio.run(consume(Settings().kafka_bootstrap_servers, topic))
    except KafkaConnectionError as error:
        print(f"Redpanda does not answer; run make infra-up first: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
