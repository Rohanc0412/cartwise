from commerce_api.main import create_app
from fastapi.testclient import TestClient


def test_health_reports_service_name() -> None:
    response = TestClient(create_app()).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "commerce-api"}
