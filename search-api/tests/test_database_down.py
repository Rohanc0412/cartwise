"""Requests while Postgres cannot be reached: a clear 503, and no 503 for a mistake in the SQL."""

import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from container_fixtures import Proxy, proxy
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from search_api.main import create_app
from search_api.settings import Settings
from search_catalog import load_fake
from sqlalchemy import text


@pytest.fixture
def database(catalog_settings: Settings) -> Iterator[Proxy]:
    with proxy(catalog_settings.postgres_host, catalog_settings.postgres_port) as database:
        yield database


@pytest.fixture
def app(catalog_settings: Settings, database: Proxy) -> FastAPI:
    address = {"postgres_host": "127.0.0.1", "postgres_port": database.port}
    return create_app(catalog_settings.model_copy(update=address), load_fake, lambda _: None, None)


@pytest.fixture
def client(app: FastAPI, database: Proxy) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as client:
        # Waits for the end of the start, and leaves open connections in the pool.
        assert client.get("/search", params={"q": "headset"}).status_code == 200
        yield client
        # The app closes its connections when it stops, and a frozen one would not answer.
        database.stop()


def assert_unavailable(response: Response) -> None:
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "service_unavailable"
    assert response.headers["retry-after"] == "5"


def test_requests_answer_503_while_postgres_is_down(client: TestClient, database: Proxy) -> None:
    database.stop()
    for mode in ("keyword", "semantic", "hybrid", "reranked"):
        assert_unavailable(client.get("/search", params={"q": "gloves", "mode": mode}))
    assert_unavailable(client.get("/autocomplete", params={"q": "glo"}))
    assert client.get("/health").status_code == 200

    database.start()
    assert client.get("/search", params={"q": "gloves"}).status_code == 200


def test_a_database_that_freezes_is_a_503(client: TestClient, database: Proxy) -> None:
    """The connections stay open: 5 seconds for the statement, and little more."""
    database.freeze()
    # Without a limit the request would wait forever, and the test with it.
    rescue = threading.Timer(12, database.stop)
    rescue.start()
    started = time.monotonic()
    response = client.get("/search", params={"q": "gloves"})
    seconds = time.monotonic() - started
    rescue.cancel()

    assert_unavailable(response)
    assert 4.5 < seconds < 6.5

    database.stop()
    database.start()
    assert client.get("/search", params={"q": "gloves"}).status_code == 200


def test_more_requests_than_connections_to_a_frozen_database_are_all_a_503(
    client: TestClient, database: Proxy
) -> None:
    """3 seconds for a free connection, 5 for the statement, and little more."""

    def request(_number: int) -> tuple[Response, float]:
        started = time.monotonic()
        response = client.get("/search", params={"q": "gloves"})
        return response, time.monotonic() - started

    requests = 40  # The API opens at most 20 connections.
    # Without a limit the last requests would wait much longer, and the test with them.
    rescue = threading.Timer(15, database.stop)
    with ThreadPoolExecutor(requests) as threads:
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
    async def broken() -> None:
        async with app.state.searcher.sessions() as session:
            await session.execute(text(statement))

    response = client.get("/broken")

    assert response.status_code == 500
    assert "retry-after" not in response.headers


def test_ready_notices_that_postgres_stopped_after_the_start(
    client: TestClient, database: Proxy
) -> None:
    assert client.get("/ready").status_code == 200

    database.stop()
    stopped = client.get("/ready")
    database.start()
    again = client.get("/ready")

    assert stopped.status_code == 503
    assert stopped.json()["error"]["code"] == "database_unavailable"
    assert again.status_code == 200


def test_ready_does_not_wait_long_for_a_database_that_never_answers(
    client: TestClient, database: Proxy
) -> None:
    database.freeze()
    started = time.monotonic()

    response = client.get("/ready")

    assert response.status_code == 503
    assert time.monotonic() - started < 6
