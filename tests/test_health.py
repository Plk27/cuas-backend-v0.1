from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint():
    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["backend"]["available"] is True
    assert "database" in body
    assert "simulated_daemon" in body


def test_app_starts():
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 200

