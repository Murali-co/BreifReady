"""Tests for the backend health endpoint."""

from fastapi.testclient import TestClient

from app.main import create_app


def test_health_returns_ok() -> None:
    """GET /health returns 200 with expected status payload."""
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "briefready-backend"
    assert payload["llm_mode"] in {"live", "replay", "off"}
