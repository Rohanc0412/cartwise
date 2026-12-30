"""Behavior shared by all endpoints: errors, CORS, request ids, logs and the OpenAPI document."""

import io
import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from commerce_api.logs import JsonFormatter
from commerce_api.main import create_app
from fastapi.testclient import TestClient

ORIGIN = "http://localhost:3100"


@pytest.fixture
def log() -> Iterator[io.StringIO]:
    """The log output of commerce-api as text."""
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("commerce_api")
    level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield output
    logger.removeHandler(handler)
    logger.setLevel(level)


def entries(log: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log.getvalue().splitlines()]


def test_unknown_paths_and_methods_use_the_error_schema() -> None:
    client = TestClient(create_app())

    missing = client.get("/nope")
    wrong_method = client.post("/health")

    assert missing.status_code == 404
    assert missing.json() == {"error": {"code": "not_found", "message": "Not Found"}}
    assert wrong_method.status_code == 405
    assert wrong_method.json()["error"]["code"] == "method_not_allowed"
    assert wrong_method.headers["allow"] == "GET"


def test_a_crash_is_logged_and_hides_its_cause(log: io.StringIO) -> None:
    app = create_app()

    @app.get("/crash")
    async def crash() -> None:
        raise RuntimeError("secret detail")

    response = TestClient(app).get("/crash", headers={"Origin": ORIGIN})

    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_server_error", "message": "Something went wrong"}
    }
    # Without this header the storefront could not read the error.
    assert response.headers["access-control-allow-origin"] == ORIGIN
    crash_entry, request_entry = entries(log)
    assert "secret detail" in crash_entry["exception"]
    assert crash_entry["request_id"] == response.headers["x-request-id"]
    assert request_entry["status"] == 500


def test_every_request_is_logged_with_its_id(log: io.StringIO) -> None:
    client = TestClient(create_app())

    ids = [client.get("/health").headers["x-request-id"] for _ in range(2)]

    logged = entries(log)
    assert ids[0] != ids[1]
    assert [entry["request_id"] for entry in logged] == ids
    first = logged[0]
    assert (first["level"], first["message"]) == ("info", "request")
    assert (first["method"], first["path"], first["status"]) == ("GET", "/health", 200)
    assert first["duration_ms"] >= 0


@pytest.mark.parametrize(
    ("sent", "kept"), [("trace-1_a", True), ("two words", False), ("x" * 65, False), ("", False)]
)
def test_a_valid_request_id_of_the_caller_is_kept(sent: str, *, kept: bool) -> None:
    response = TestClient(create_app()).get("/health", headers={"X-Request-ID": sent})

    assert (response.headers["x-request-id"] == sent) is kept
    assert response.headers["x-request-id"]


@pytest.mark.parametrize("origin", [ORIGIN, "http://127.0.0.1:3100"])
def test_cors_allows_only_the_storefront(origin: str) -> None:
    client = TestClient(create_app())
    preflight = {"Access-Control-Request-Method": "GET"}

    allowed = client.options("/products", headers={"Origin": origin, **preflight})
    denied = client.options("/products", headers={"Origin": "http://evil.test", **preflight})

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == origin
    assert "access-control-allow-origin" not in denied.headers


def test_openapi_describes_every_endpoint() -> None:
    document = create_app().openapi()

    assert set(document["paths"]) == {
        "/health",
        "/ready",
        "/products",
        "/products/{product_id}",
        "/products/{product_id}/reviews",
        "/categories",
        "/auth/sample-shoppers",
        "/auth/sign-in",
        "/auth/sign-out",
        "/auth/me",
        "/cart",
        "/cart/items",
        "/cart/items/{product_id}",
        "/checkout",
        "/checkout/holds",
        "/checkout/{checkout_id}/cancel",
        "/orders/{order_id}",
    }
    for path, methods in document["paths"].items():
        for operation in methods.values():
            assert operation["tags"], path
            assert operation["summary"], path
    schemas = document["components"]["schemas"]
    assert "HTTPValidationError" not in schemas
    assert "examples" in schemas["ProductDetail"]["properties"]["title"]
    not_found = document["paths"]["/products/{product_id}"]["get"]["responses"]["404"]
    assert not_found["content"]["application/json"]["example"]["error"]["code"] == (
        "product_not_found"
    )
