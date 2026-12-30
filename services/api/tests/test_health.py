import pytest
from fastapi.testclient import TestClient
from finrag_api.main import app


def test_health_endpoint() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "finrag-api"}


def test_readiness_requires_database_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "")
    response = TestClient(app).get("/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database is not configured"}
