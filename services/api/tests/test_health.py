import pytest
from fastapi.testclient import TestClient
from finrag_api.core.middleware import (
    RequestRateLimitMiddleware,
    SecretRedactionAndAuditMiddleware,
)
from finrag_api.main import app
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route


def test_health_endpoint() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "finrag-api"}


def test_http_requests_echo_only_valid_correlation_ids() -> None:
    with TestClient(app) as client:
        supplied = client.get("/health", headers={"X-Correlation-ID": "trace-id-0001"})
        invalid = client.get("/health", headers={"X-Correlation-ID": "contains spaces"})

    assert supplied.headers["x-correlation-id"] == "trace-id-0001"
    generated = invalid.headers["x-correlation-id"]
    assert generated != "contains spaces"
    assert len(generated) == 36


def test_readiness_requires_database_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "")
    response = TestClient(app).get("/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "Database is not configured"}


async def protected_endpoint(request: Request) -> JSONResponse:
    return JSONResponse({"token": "secret-token", "status": "ok"})


def test_security_middlewares_rate_limit_and_redact_response_secrets() -> None:
    starlette_app = Starlette(routes=[Route("/test", protected_endpoint)])
    rate_limited_app = RequestRateLimitMiddleware(
        starlette_app,
        requests=1,
        window_seconds=60,
    )
    secured_app = SecretRedactionAndAuditMiddleware(rate_limited_app)

    client = TestClient(secured_app)
    first = client.get("/test")
    second = client.get("/test")

    assert first.status_code == 200
    assert first.json() == {"token": "[REDACTED]", "status": "ok"}
    assert second.status_code == 429
