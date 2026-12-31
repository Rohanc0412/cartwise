"""Pytest plugin with the Postgres, Redis and Redpanda containers that all tests share.

The conftest.py of the repository loads it, so one run of pytest starts each container at most once,
and only when a test needs it.
"""

import asyncio
import logging
import threading
import time
from collections.abc import Awaitable, Callable, Coroutine, Iterator
from contextlib import contextmanager

import asyncpg
import pytest
from aiokafka import AIOKafkaConsumer
from aiokafka.errors import KafkaError
from alembic import command
from alembic.config import Config
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.exc import DBAPIError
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

# The seconds before the second and the third attempt to open a connection.
RETRY_DELAYS = (0.5, 1.0)
# "The specified network name is no longer available": Windows reports some resets like this, and
# Python has no exception class of its own for it.
WINERROR_NETNAME_DELETED = 64

logger = logging.getLogger(__name__)
startups: list[str] = []
retries: list[str] = []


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


def is_lost_connection(error: BaseException | None) -> bool:
    """Whether the network reset or refused a connection, as Docker sometimes does on Windows."""
    if isinstance(error, RedisConnectionError):
        # Also the class of a wrong password; the cause is the error of the socket, if there is one.
        error = error.__cause__
    elif isinstance(error, DBAPIError) and error.orig:
        # SQLAlchemy wraps its own copy of the error, whose cause is the one of asyncpg.
        error = error.orig.__cause__
    return (
        isinstance(
            error,
            # asyncpg raises the last one when the connection closes while it signs in.
            ConnectionResetError | ConnectionRefusedError | asyncpg.ConnectionDoesNotExistError,
        )
        or getattr(error, "winerror", None) == WINERROR_NETNAME_DELETED
    )


def delay_before_retry(name: str, attempt: int, error: Exception) -> float | None:
    """Log the retry and return the seconds to wait, or None if the error is final."""
    if attempt > len(RETRY_DELAYS) or not is_lost_connection(error):
        return None
    delay = RETRY_DELAYS[attempt - 1]
    message = f"{name}: connection attempt {attempt} failed, next in {delay:g} s: {error!r}"
    if error.__cause__:  # The error of redis-py does not show the one of the socket.
        message += f" from {error.__cause__!r}"
    logger.warning(message)
    retries.append(message)
    return delay


async def retry_connection[T](name: str, connect: Callable[[], Awaitable[T]]) -> T:
    """Call connect again if the connection was lost. It must only connect, never run a query."""
    attempt = 1
    while True:
        try:
            return await connect()
        except Exception as error:
            delay = delay_before_retry(name, attempt, error)
            if delay is None:
                raise
        await asyncio.sleep(delay)
        attempt += 1


def retry_connection_sync[T](name: str, connect: Callable[[], T]) -> T:
    """Do the same as retry_connection for code without asyncio."""
    attempt = 1
    while True:
        try:
            return connect()
        except Exception as error:
            delay = delay_before_retry(name, attempt, error)
            if delay is None:
                raise
        time.sleep(delay)
        attempt += 1


async def connect_postgres(url: str, *, timeout: float = 60) -> asyncpg.Connection:
    """Open a connection to Postgres; the caller closes it."""
    return await retry_connection("Postgres", lambda: asyncpg.connect(url, timeout=timeout))


def connect_redis(url: str, *, decode_responses: bool = False) -> Redis:
    """Return a client of the test Redis whose pool holds an open connection."""
    client = Redis.from_url(url, decode_responses=decode_responses)
    pool = client.connection_pool
    # The client itself would connect with its first command, which must not be retried.
    retry_connection_sync("Redis", lambda: pool.release(pool.get_connection()))
    return client


async def connect_async_redis(
    url: str, *, decode_responses: bool = False, connections: int = 1
) -> AsyncRedis:
    """Do the same as connect_redis for asyncio, with a connection for each simultaneous command."""
    client = AsyncRedis.from_url(url, decode_responses=decode_responses)
    pool = client.connection_pool
    opened = [await retry_connection("Redis", pool.get_connection) for _ in range(connections)]
    for connection in opened:
        await pool.release(connection)
    return client


def migrate(config: Config) -> None:
    """Bring a test database up to date.

    Unlike the functions above, this repeats more than the connection. That is safe only for an
    upgrade: each migration commits together with its revision, so Alembic skips the finished ones,
    and 0005, which cannot run in a transaction, first removes what a failed run left.
    """
    retry_connection_sync("Migrations", lambda: command.upgrade(config, "head"))


class Proxy:
    """Passes connections on to a server, and can act as if that server went away.

    So a test can lose the database without stopping the container that the other tests use.
    """

    def __init__(self, host: str, port: int) -> None:
        self._target = (host, port)
        self._loop = asyncio.new_event_loop()
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()
        self._connections: set[asyncio.Task[None]] = set()
        self._answers = asyncio.Event()
        self.port = 0

    def start(self) -> None:
        """Accept connections, after a stop at the same port again."""
        self._run(self._start())

    def stop(self) -> None:
        """Break all connections and refuse new ones."""
        self._run(self._stop())

    def freeze(self) -> None:
        """Keep all connections, but pass nothing on any more."""
        self._loop.call_soon_threadsafe(self._answers.clear)

    def _run(self, work: Coroutine[None, None, None]) -> None:
        asyncio.run_coroutine_threadsafe(work, self._loop).result(10)

    async def _start(self) -> None:
        self._answers.set()
        self._server = await asyncio.start_server(self._connect, "127.0.0.1", self.port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def _stop(self) -> None:
        if self._server:
            self._server.close()
            self._server = None
        for writer in self._writers:
            writer.transport.abort()
        self._writers.clear()
        self._answers.set()  # So that frozen connections end too.
        if self._connections:
            await asyncio.wait(self._connections, timeout=5)

    async def _connect(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task:
            self._connections.add(task)
            task.add_done_callback(self._connections.discard)
        self._writers.add(writer)
        server_reader, server_writer = await asyncio.open_connection(*self._target)
        self._writers.add(server_writer)
        await asyncio.gather(self._pass(reader, server_writer), self._pass(server_reader, writer))

    async def _pass(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while data := await reader.read(65536):
                await self._answers.wait()
                writer.write(data)
                await writer.drain()
        except OSError:  # The connection is broken.
            pass
        finally:
            writer.close()


@contextmanager
def proxy(host: str, port: int) -> Iterator[Proxy]:
    """Run a proxy to a server in a thread of its own."""
    running = Proxy(host, port)
    loop = running._loop
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    try:
        running.start()
        yield running
        running.stop()
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(10)


def report_startup(name: str, start: float) -> None:
    message = f"{name} was ready after {time.monotonic() - start:.1f} s"
    logger.info(message)
    startups.append(message)


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Show startup times and retries in every run; pytest shows logs only for failed tests."""
    if startups or retries:
        terminalreporter.section("test containers")
        for message in startups + retries:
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
