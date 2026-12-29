"""Pytest plugin with the Postgres, Redis and Redpanda containers that all tests share.

The conftest.py of the repository loads it, so one run of pytest starts each container at most once,
and only when a test needs it.
"""

import asyncio
import logging
import time
from collections.abc import Callable, Iterator

import asyncpg
import pytest
from aiokafka import AIOKafkaConsumer
from aiokafka.errors import KafkaError
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from testcontainers.community.kafka import RedpandaContainer
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer

# The versions of docker-compose.yml, which `make test-images` downloads.
POSTGRES_IMAGE = "pgvector/pgvector:0.8.7-pg16"
REDIS_IMAGE = "redis:7.4.12-alpine"
REDPANDA_IMAGE = "redpandadata/redpanda:v26.3.2"

STARTUP_TIMEOUT = 120.0
# An attempt can hang while Docker sets up the port. A short limit lets the next attempt succeed;
# the default of asyncpg is 60 seconds.
ATTEMPT_TIMEOUT = 5.0

# Errors of a server that is still starting. Others, such as a wrong password, fail at once.
NOT_READY = (
    OSError,  # Includes TimeoutError and ConnectionError.
    asyncpg.PostgresConnectionError,
    asyncpg.CannotConnectNowError,
    RedisConnectionError,
    RedisTimeoutError,
    KafkaError,
)

logger = logging.getLogger(__name__)
startups: list[str] = []


def wait_until_ready(
    name: str,
    check: Callable[[], None],
    timeout: float = STARTUP_TIMEOUT,
    interval: float = 0.25,
) -> None:
    """Call check until it raises no error of a starting server."""
    deadline = time.monotonic() + timeout
    attempt = 1
    while True:
        try:
            check()
        except NOT_READY as error:
            logger.info("%s: attempt %d failed: %r", name, attempt, error)
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"{name} did not answer within {timeout:g} s; last error: {error!r}"
                ) from error
            attempt += 1
            time.sleep(interval)
        else:
            logger.info("%s answered on attempt %d", name, attempt)
            return


def report_startup(name: str, start: float) -> None:
    message = f"{name} was ready after {time.monotonic() - start:.1f} s"
    logger.info(message)
    startups.append(message)


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Show the startup times in every run; pytest shows logs only for failed tests."""
    if startups:
        terminalreporter.section("test containers")
        for message in startups:
            terminalreporter.line(message)


@pytest.fixture(scope="session")
def postgres() -> Iterator[PostgresContainer]:
    """The Postgres server of this test run. Tests that change tables use their own database."""
    start = time.monotonic()
    # Testcontainers itself waits up to 120 s for a query inside the container. That does not show
    # that the port on the host works, so query once more from here.
    with PostgresContainer(POSTGRES_IMAGE) as container:
        url = container.get_connection_url(driver=None)

        async def select_one() -> None:
            connection = await asyncpg.connect(url, timeout=ATTEMPT_TIMEOUT)
            try:
                await connection.fetchval("SELECT 1", timeout=ATTEMPT_TIMEOUT)
            finally:
                connection.terminate()

        wait_until_ready("Postgres", lambda: asyncio.run(select_one()))
        report_startup("Postgres", start)
        yield container


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    """The URL of the Redis server of this test run."""
    start = time.monotonic()
    # RedisContainer waits with a ping that has no time limit, so it could hang.
    with DockerContainer(REDIS_IMAGE).with_exposed_ports(6379) as container:
        url = f"redis://{container.get_container_host_ip()}:{container.get_exposed_port(6379)}/0"

        def ping() -> None:
            with Redis.from_url(
                url, socket_connect_timeout=ATTEMPT_TIMEOUT, socket_timeout=ATTEMPT_TIMEOUT
            ) as client:
                client.ping()

        wait_until_ready("Redis", ping)
        report_startup("Redis", start)
        yield url


@pytest.fixture(scope="session")
def kafka_servers() -> Iterator[str]:
    """The address of the Redpanda server of this test run."""
    start = time.monotonic()
    container = RedpandaContainer(REDPANDA_IMAGE)
    try:
        # Not in a with statement, which allows only 10 seconds.
        container.start(timeout=STARTUP_TIMEOUT)
        servers: str = container.get_bootstrap_server()

        async def list_topics() -> None:
            timeout = int(ATTEMPT_TIMEOUT * 1000)
            consumer = AIOKafkaConsumer(bootstrap_servers=servers, request_timeout_ms=timeout)
            try:
                await consumer.start()
                await consumer.topics()
            finally:
                await consumer.stop()

        wait_until_ready("Redpanda", lambda: asyncio.run(list_topics()))
        report_startup("Redpanda", start)
        yield servers
    finally:
        container.stop()
