import socket
from collections.abc import Iterator

import pytest
from commerce_api.main import create_app
from commerce_api.settings import Settings
from fastapi.testclient import TestClient


@pytest.fixture
def client_without_database() -> Iterator[TestClient]:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]  # Free again, so that nothing listens there.
    with TestClient(create_app(Settings(postgres_port=port))) as client:
        yield client


def test_health_reports_service_name() -> None:
    response = TestClient(create_app()).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "commerce-api"}


def test_health_does_not_need_the_database(client_without_database: TestClient) -> None:
    assert client_without_database.get("/health").status_code == 200


def test_ready_when_postgres_answers(client: TestClient) -> None:
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "commerce-api"}


def test_not_ready_without_postgres(client_without_database: TestClient) -> None:
    response = client_without_database.get("/ready")

    assert response.status_code == 503
    assert response.json() == {
        "error": {"code": "database_unavailable", "message": "Postgres does not answer"}
    }
