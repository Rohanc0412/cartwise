import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from search_api.main import create_app
from search_api.settings import Settings


def preflight(client: TestClient, origin: str) -> Response:
    headers = {"Origin": origin, "Access-Control-Request-Method": "GET"}
    return client.options("/health", headers=headers)


@pytest.mark.parametrize("origin", ["http://localhost:3100", "http://127.0.0.1:3100"])
def test_cors_allows_only_the_storefront(origin: str) -> None:
    client = TestClient(create_app())

    allowed = preflight(client, origin)
    denied = preflight(client, "http://evil.test")

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == origin
    assert "GET" in allowed.headers["access-control-allow-methods"]
    assert "access-control-allow-origin" not in denied.headers


def test_the_environment_sets_the_allowed_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STOREFRONT_ORIGINS", '["https://shop.example"]')
    client = TestClient(create_app(Settings()))

    allowed = preflight(client, "https://shop.example")
    denied = preflight(client, "http://127.0.0.1:3100")

    assert allowed.headers["access-control-allow-origin"] == "https://shop.example"
    assert "access-control-allow-origin" not in denied.headers
