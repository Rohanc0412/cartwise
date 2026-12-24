import logging
import re

import asyncpg
import pytest
from container_fixtures import wait_until_ready
from redis import Redis
from testcontainers.community.postgres import PostgresContainer


def test_a_failed_attempt_is_tried_again(caplog: pytest.LogCaptureFixture) -> None:
    errors: list[Exception] = [TimeoutError("no answer"), ConnectionRefusedError("no server")]

    def check() -> None:
        if errors:
            raise errors.pop(0)

    with caplog.at_level(logging.INFO):
        wait_until_ready("Sample", check, timeout=5, interval=0)

    assert not errors
    assert "Sample answered on attempt 3" in caplog.text


def test_the_error_names_the_service_and_the_last_failure() -> None:
    def check() -> None:
        raise ConnectionRefusedError("no server")

    with pytest.raises(TimeoutError, match=r"Sample .* 0\.05 s.*no server"):
        wait_until_ready("Sample", check, timeout=0.05, interval=0.01)


def test_an_unexpected_error_is_not_tried_again() -> None:
    calls = 0

    def check() -> None:
        nonlocal calls
        calls += 1
        raise asyncpg.InvalidPasswordError("wrong password")

    with pytest.raises(asyncpg.InvalidPasswordError):
        wait_until_ready("Sample", check, timeout=5, interval=0)

    assert calls == 1


async def test_postgres_answers_from_the_host(postgres: PostgresContainer) -> None:
    connection = await asyncpg.connect(postgres.get_connection_url(driver=None), timeout=5)
    try:
        assert await connection.fetchval("SELECT 1") == 1
    finally:
        await connection.close()


def test_redis_answers_from_the_host(redis_url: str) -> None:
    assert re.fullmatch(r"redis://[^:/]+:\d+/0", redis_url)
    with Redis.from_url(redis_url, socket_timeout=5) as client:
        assert client.ping() is True
