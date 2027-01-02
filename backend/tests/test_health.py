"""Tests for the backend health endpoint."""

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app
from app.pipeline.nli import load_nli_model, reset_nli_cache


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


def test_enable_nli_false_disables_model_loading(monkeypatch: object) -> None:
    """When ENABLE_NLI=false, NLI is skipped without loading ONNX Runtime."""
    monkeypatch.setenv("ENABLE_NLI", "false")  # type: ignore[attr-defined]
    get_settings.cache_clear()
    reset_nli_cache()
    try:
        model = load_nli_model()
        assert model.is_available is False
        app = create_app()
        with TestClient(app) as client:
            payload = client.get("/health").json()
        assert payload["nli_available"] is False
    finally:
        monkeypatch.delenv("ENABLE_NLI", raising=False)  # type: ignore[attr-defined]
        get_settings.cache_clear()
        reset_nli_cache()
