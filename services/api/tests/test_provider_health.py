import pytest
from fastapi.testclient import TestClient
from finrag_api.core.dependencies import get_current_principal
from finrag_api.main import app
from finrag_core.authentication.service import AuthenticatedPrincipal
from finrag_core.persistence.models import AuthSession, User


def test_provider_health_endpoint_is_credential_safe_and_reports_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    monkeypatch.setenv("NVIDIA_MODEL", "")
    monkeypatch.setenv("NVIDIA_SECONDARY_MODEL", "")

    def authenticated_principal() -> AuthenticatedPrincipal:
        return AuthenticatedPrincipal(user=User(), session=AuthSession())

    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_principal,
        authenticated_principal,
    )
    with TestClient(app) as client:
        response = client.get("/api/v1/providers/nvidia/health")

    assert response.status_code == 200
    assert response.json()["provider"] == "nvidia"
    assert response.json()["configured"] is False
    assert response.json()["healthy"] is False
    assert "api_key" not in response.json()
    assert "secret" not in response.text.lower()
