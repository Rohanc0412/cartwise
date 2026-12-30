import logging
import re

import asyncpg
import container_fixtures
import pytest
from alembic.config import Config
from container_fixtures import (
    migrate,
    retry_connection,
    retry_connection_sync,
    wait_until_ready,
)
from redis import Redis
from redis.exceptions import AuthenticationError
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import DBAPIError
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


class NetnameDeletedError(OSError):
    """WinError 64 as an OSError, which other systems than Windows cannot create."""

    winerror = 64


def redis_error(cause: Exception) -> RedisConnectionError:
    error = RedisConnectionError("cannot connect")
    error.__cause__ = cause
    return error


def sqlalchemy_error(cause: Exception) -> DBAPIError:
    copy = Exception(str(cause))
    copy.__cause__ = cause
    return DBAPIError("SELECT 1", None, copy)


class FakeConnector:
    """Raises the errors one after the other, then connects."""

    def __init__(self, *errors: Exception) -> None:
        self.errors = list(errors)
        self.calls = 0

    def connect(self) -> str:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "connected"

    async def connect_async(self) -> str:
        return self.connect()


@pytest.fixture
def retries(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The retries of one test, without waiting and without showing them in the summary."""
    messages: list[str] = []
    monkeypatch.setattr(container_fixtures, "retries", messages)
    monkeypatch.setattr(container_fixtures, "RETRY_DELAYS", (0.0, 0.0))
    return messages


@pytest.mark.parametrize(
    "error",
    [
        ConnectionResetError("reset"),
        ConnectionRefusedError("refused"),
        NetnameDeletedError("network name deleted"),
        asyncpg.ConnectionDoesNotExistError("closed"),
        redis_error(ConnectionResetError("reset")),
        sqlalchemy_error(asyncpg.ConnectionDoesNotExistError("closed")),
    ],
    ids=lambda error: type(error).__name__,
)
async def test_a_lost_connection_is_opened_again(
    error: Exception, retries: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    connector = FakeConnector(error, error)
    assert await retry_connection("Sample", connector.connect_async) == "connected"
    assert connector.calls == 3

    connector = FakeConnector(error, error)
    assert retry_connection_sync("Sample", connector.connect) == "connected"
    assert connector.calls == 3

    assert [record.getMessage() for record in caplog.records] == retries
    assert len(retries) == 4
    assert all(repr(error) in message for message in retries)


async def test_the_third_lost_connection_is_final(retries: list[str]) -> None:
    connector = FakeConnector(*(ConnectionResetError(f"reset {n}") for n in (1, 2, 3)))
    with pytest.raises(ConnectionResetError, match="reset 3"):
        await retry_connection("Sample", connector.connect_async)
    assert connector.calls == 3
    assert len(retries) == 2


@pytest.mark.parametrize(
    "error",
    [
        asyncpg.InvalidPasswordError("wrong password"),
        asyncpg.UndefinedTableError("no such table"),
        AuthenticationError("wrong password"),
        sqlalchemy_error(asyncpg.UndefinedTableError("no such table")),
        TimeoutError("no answer"),
        AssertionError("wrong result"),
    ],
    ids=lambda error: type(error).__name__,
)
async def test_another_error_is_not_retried(error: Exception, retries: list[str]) -> None:
    connector = FakeConnector(error)
    with pytest.raises(type(error)):
        await retry_connection("Sample", connector.connect_async)
    assert connector.calls == 1

    connector = FakeConnector(error)
    with pytest.raises(type(error)):
        retry_connection_sync("Sample", connector.connect)
    assert connector.calls == 1
    assert not retries


def test_migrations_continue_after_a_lost_connection(
    retries: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    connector = FakeConnector(
        ConnectionRefusedError("refused"),
        sqlalchemy_error(asyncpg.ConnectionDoesNotExistError("closed")),
    )
    config = Config()
    upgrades: list[tuple[Config, str]] = []

    def upgrade(config: Config, revision: str) -> None:
        upgrades.append((config, revision))
        connector.connect()

    monkeypatch.setattr("alembic.command.upgrade", upgrade)
    migrate(config)
    assert upgrades == [(config, "head")] * 3
    assert len(retries) == 2


def test_a_failed_migration_is_not_repeated(
    retries: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    connector = FakeConnector(sqlalchemy_error(asyncpg.DuplicateTableError("exists")))
    monkeypatch.setattr("alembic.command.upgrade", lambda *_: connector.connect())
    with pytest.raises(DBAPIError):
        migrate(Config())
    assert connector.calls == 1
    assert not retries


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
