"""Requests while Postgres cannot be reached: a clear 503, and no 503 for a mistake in the SQL."""

import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from commerce_api.db import SessionDep
from commerce_api.main import create_app
from commerce_api.settings import Settings
from container_fixtures import Proxy, proxy
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import text


@pytest.fixture
def database(catalog_settings: Settings) -> Iterator[Proxy]:
    with proxy(catalog_settings.postgres_host, catalog_settings.postgres_port) as database:
        yield database


@pytest.fixture
def app(catalog_settings: Settings, database: Proxy) -> FastAPI:
    address = {"postgres_host": "127.0.0.1", "postgres_port": database.port}
    return create_app(catalog_settings.model_copy(update=address))


@pytest.fixture
def client(app: FastAPI, database: Proxy) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
        # The app closes its connections when it stops, and a frozen one would not answer.
        database.stop()


def assert_unavailable(response: Response) -> None:
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "service_unavailable"
    assert response.headers["retry-after"] == "5"


def assert_unavailable_in_time(client: TestClient, path: str, database: Proxy) -> None:
    """Request the path from a frozen database: 5 seconds for the statement, and little more."""
    # Without a limit the request would wait forever, and the test with it.
    rescue = threading.Timer(12, database.stop)
    rescue.start()
    started = time.monotonic()
    response = client.get(path)
    seconds = time.monotonic() - started
    rescue.cancel()

    assert_unavailable(response)
    assert 4.5 < seconds < 6.5


def test_requests_answer_503_while_postgres_is_down(client: TestClient, database: Proxy) -> None:
    assert client.get("/products").status_code == 200  # Leaves an open connection in the pool.

    database.stop()
    for path in ("/products", "/categories", "/products/P01"):
        assert_unavailable(client.get(path))
    assert client.get("/health").status_code == 200

    database.start()
    assert client.get("/products").status_code == 200


def test_a_connection_that_is_lost_between_statements_is_a_503(
    app: FastAPI, client: TestClient, database: Proxy
) -> None:
    @app.get("/lost")
    async def lost(session: SessionDep) -> None:
        await session.execute(text("SELECT 1"))
        database.stop()
        await session.execute(text("SELECT 1"))

    assert_unavailable(client.get("/lost"))


def test_a_database_that_never_answers_is_a_503(client: TestClient, database: Proxy) -> None:
    """The limit is for a new connection; the storefront itself waits 10 seconds."""
    database.freeze()

    response = client.get("/products")

    assert_unavailable(response)
    assert response.elapsed.total_seconds() < 8


def test_a_frozen_connection_of_the_pool_is_a_503(client: TestClient, database: Proxy) -> None:
    assert client.get("/products").status_code == 200  # Leaves an open connection in the pool.
    database.freeze()

    assert_unavailable_in_time(client, "/products", database)

    database.stop()
    database.start()
    assert client.get("/products").status_code == 200


def test_a_database_that_freezes_during_a_request_is_a_503(
    app: FastAPI, client: TestClient, database: Proxy
) -> None:
    @app.get("/frozen")
    async def frozen(session: SessionDep) -> None:
        await session.execute(text("SELECT 1"))
        database.freeze()
        await session.execute(text("SELECT 1"))

    assert_unavailable_in_time(client, "/frozen", database)


def test_a_statement_over_the_limit_is_stopped_in_postgres(catalog_settings: Settings) -> None:
    """Else it would go on, with its locks, after the client has its answer."""
    settings = catalog_settings.model_copy(update={"db_command_timeout_seconds": 0.5})
    app = create_app(settings)

    @app.get("/slow")
    async def slow(session: SessionDep) -> None:
        await session.execute(text("SELECT pg_sleep(20)"))

    @app.get("/running")
    async def running(session: SessionDep) -> int:
        count = await session.scalar(
            text(
                "SELECT count(*) FROM pg_stat_activity"
                " WHERE state = 'active' AND query LIKE 'SELECT pg_sleep(20)%'"
            )
        )
        return int(count or 0)

    with TestClient(app, raise_server_exceptions=False) as client:
        assert_unavailable(client.get("/slow"))
        assert client.get("/running").json() == 0


def test_more_requests_than_connections_to_a_frozen_database_are_all_a_503(
    client: TestClient, database: Proxy
) -> None:
    """3 seconds for a free connection, 5 for the statement, and little more."""

    def request(_number: int) -> tuple[Response, float]:
        started = time.monotonic()
        response = client.get("/categories")
        return response, time.monotonic() - started

    requests = 40  # The API opens at most 15 connections.
    # Without a limit the last requests would wait much longer, and the test with them.
    rescue = threading.Timer(15, database.stop)
    with ThreadPoolExecutor(requests) as threads:
        # Leaves several open connections in the pool.
        assert {response.status_code for response, _ in threads.map(request, range(10))} == {200}
        database.freeze()
        rescue.start()
        answers = list(threads.map(request, range(requests)))
    rescue.cancel()

    for response, _ in answers:
        assert_unavailable(response)
    assert max(seconds for _, seconds in answers) < 9


@pytest.mark.parametrize("statement", ["SELECT 1 / 0", "SELECT * FROM missing"])
def test_an_sql_error_stays_a_500(app: FastAPI, client: TestClient, statement: str) -> None:
    @app.get("/broken")
    async def broken(session: SessionDep) -> None:
        await session.execute(text(statement))

    response = client.get("/broken")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_server_error"
    assert "retry-after" not in response.headers
