import pytest
from fastapi.testclient import TestClient
from finrag_api.core.config import get_settings
from finrag_api.core.dependencies import get_current_principal
from finrag_api.main import app
from finrag_core.authentication.service import AuthenticatedPrincipal
from finrag_core.persistence.models import AuthSession, User
from finrag_core.providers.nvidia import NvidiaProviderConfig
from pydantic import ValidationError


def test_provider_health_endpoint_is_credential_safe_and_reports_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NVIDIA_PRIMARY_API_KEY", "")
    monkeypatch.setenv("NVIDIA_PRIMARY_MODEL", "")
    monkeypatch.setenv("NVIDIA_SECONDARY_API_KEY", "")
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


@pytest.mark.parametrize(
    "values",
    [
        {"nvidia_primary_api_key": "test-key"},
        {"nvidia_primary_model": "qwen/qwen4-35b-a3b"},
        {
            "nvidia_primary_api_key": "test-key",
            "nvidia_primary_model": "qwen/qwen4-35b-a3b",
            "nvidia_secondary_model": "secondary-model",
        },
        {
            "nvidia_secondary_api_key": "test-secondary-key",
            "nvidia_secondary_model": "secondary-model",
        },
    ],
)
def test_settings_reject_incomplete_nvidia_model_key_pairs(
    values: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "NVIDIA_PRIMARY_API_KEY",
        "NVIDIA_PRIMARY_MODEL",
        "NVIDIA_SECONDARY_API_KEY",
        "NVIDIA_SECONDARY_MODEL",
    ):
        monkeypatch.setenv(name, values.get(name.lower(), ""))
    with pytest.raises(ValidationError):
        get_settings()


def test_settings_provide_separate_nvidia_connection_and_read_timeouts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NVIDIA_PRIMARY_API_KEY", "test-key")
    monkeypatch.setenv("NVIDIA_PRIMARY_MODEL", "qwen/qwen4-35b-a3b")
    monkeypatch.setenv("NVIDIA_SECONDARY_API_KEY", "")
    monkeypatch.setenv("NVIDIA_SECONDARY_MODEL", "")
    monkeypatch.setenv("NVIDIA_CONNECT_TIMEOUT_SECONDS", "8")
    monkeypatch.setenv("NVIDIA_READ_TIMEOUT_SECONDS", "240")
    settings = get_settings()

    assert settings.nvidia_connect_timeout_seconds == 8
    assert settings.nvidia_read_timeout_seconds == 240
    config = NvidiaProviderConfig.from_settings(settings)
    assert config.connect_timeout_seconds == 8
    assert config.read_timeout_seconds == 240
