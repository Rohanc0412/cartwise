import asyncio
import re

import pytest
from aiokafka import AIOKafkaProducer
from consume import consume


async def _produce(servers: str, topic: str, *messages: tuple[bytes | None, bytes | None]) -> None:
    async with AIOKafkaProducer(bootstrap_servers=servers) as producer:
        for key, value in messages:
            await producer.send_and_wait(topic, value, key)


def test_prints_every_event_and_stops(
    kafka_servers: str, capsys: pytest.CaptureFixture[str]
) -> None:
    messages = ((b"order-1", '{"title": "Säge"}'.encode()), (None, b"\xff"), (b"order-1", None))
    asyncio.run(_produce(kafka_servers, "consume-test", *messages))

    assert asyncio.run(consume(kafka_servers, "consume-test")) == 0

    *lines, summary = capsys.readouterr().out.splitlines()
    contents = [re.sub(r"^0:(\d) \S+Z ", r"\1 ", line) for line in lines]
    assert contents == [
        '0 order-1 {"title": "Säge"}',
        "1 - \N{REPLACEMENT CHARACTER}",
        "2 order-1 -",
    ]
    assert summary == "3 events in consume-test"


def test_an_unknown_topic_is_not_created(
    kafka_servers: str, capsys: pytest.CaptureFixture[str]
) -> None:
    for _ in range(2):
        assert asyncio.run(consume(kafka_servers, "no-such-topic")) == 1
        assert "There is no topic no-such-topic" in capsys.readouterr().out
