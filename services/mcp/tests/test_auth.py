from typing import cast

import httpx
import pytest
from finrag_mcp.auth import (
    OAuthIntrospectionTokenVerifier,
    OAuthIntrospectionUnavailable,
    OAuthResourceServerConfig,
)
from finrag_mcp.server import _require_tool_scope
from mcp.server.auth.provider import AccessToken
from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import SecretStr


def _config() -> OAuthResourceServerConfig:
    return OAuthResourceServerConfig(
        issuer="https://identity.example.test",
        resource="https://api.example.test/mcp",
        introspection_endpoint="https://identity.example.test/oauth/introspect",
        client_id="finrag-mcp",
        client_secret=SecretStr("introspection-secret"),
    )


@pytest.mark.asyncio
async def test_oauth_introspection_validates_issuer_audience_expiry_and_subject() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://identity.example.test/oauth/introspect"
        assert request.headers["authorization"].startswith("Basic ")
        assert b"token=opaque-access-token" in request.content
        return httpx.Response(
            200,
            json={
                "active": True,
                "client_id": "independent-mcp-client",
                "sub": "00000000-0000-0000-0000-000000000001",
                "aud": "https://api.example.test/mcp",
                "iss": "https://identity.example.test",
                "exp": 4_102_444_800,
                "scope": "finrag:documents:read finrag:reports:read",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        verifier = OAuthIntrospectionTokenVerifier(_config(), client=client)
        access = await verifier.verify_token("opaque-access-token")

    assert access is not None
    assert access.subject == "00000000-0000-0000-0000-000000000001"
    assert access.scopes == ["finrag:documents:read", "finrag:reports:read"]
    assert access.resource == "https://api.example.test/mcp"


@pytest.mark.asyncio
async def test_oauth_introspection_rejects_revoked_wrong_audience_or_invalid_subject() -> None:
    payload: dict[str, object] = {
        "active": True,
        "client_id": "independent-mcp-client",
        "sub": "00000000-0000-0000-0000-000000000001",
        "aud": "https://api.example.test/mcp",
        "exp": 4_102_444_800,
        "scope": "finrag:documents:read",
    }

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
    ) as client:
        verifier = OAuthIntrospectionTokenVerifier(_config(), client=client)
        assert await verifier.verify_token("token") is not None

        payload["active"] = False
        assert await verifier.verify_token("token") is None

        payload["active"] = True
        payload["aud"] = "https://other.example.test/mcp"
        assert await verifier.verify_token("token") is None

        payload["aud"] = "https://api.example.test/mcp"
        payload["sub"] = "not-a-fingrag-user-uuid"
        assert await verifier.verify_token("token") is None


@pytest.mark.asyncio
async def test_oauth_introspection_outage_fails_closed_without_logging_token(caplog) -> None:
    def fail(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("identity provider unavailable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
        verifier = OAuthIntrospectionTokenVerifier(_config(), client=client)
        with pytest.raises(OAuthIntrospectionUnavailable):
            await verifier.verify_token("secret-token-value")

    assert "secret-token-value" not in caplog.text


def test_oauth_resource_server_urls_must_use_https() -> None:
    with pytest.raises(ValueError, match="absolute HTTPS"):
        OAuthResourceServerConfig(
            issuer="http://identity.example.test",
            resource="https://api.example.test/mcp",
            introspection_endpoint="https://identity.example.test/oauth/introspect",
            client_id="finrag-mcp",
            client_secret=SecretStr("introspection-secret"),
        )


def test_oauth_client_cannot_bypass_scopes_with_native_session_client_id(monkeypatch) -> None:
    access = AccessToken(
        token="opaque-token",
        client_id="finrag-user-session",
        scopes=[],
        subject="00000000-0000-0000-0000-000000000001",
        claims={},
    )
    monkeypatch.setattr("finrag_mcp.server.get_access_token", lambda: access)

    with pytest.raises(ToolError, match="insufficient_scope:finrag:research:write"):
        _require_tool_scope(cast(Context, object()), "research_question")
