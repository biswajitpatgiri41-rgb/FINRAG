"""OAuth 2.1 resource-server validation against an operator-managed issuer."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from mcp.server.auth.provider import AccessToken
from pydantic import SecretStr

logger = logging.getLogger(__name__)


class OAuthIntrospectionUnavailable(RuntimeError):
    """The configured authorization server could not validate an MCP access token."""


@dataclass(frozen=True)
class OAuthResourceServerConfig:
    issuer: str
    resource: str
    introspection_endpoint: str
    client_id: str
    client_secret: SecretStr
    timeout_seconds: float = 5

    def __post_init__(self) -> None:
        for field_name in ("issuer", "resource", "introspection_endpoint"):
            parsed = urlsplit(getattr(self, field_name))
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(f"{field_name} must be an absolute HTTPS URL without query.")
        if not self.client_id.strip():
            raise ValueError("OAuth introspection client ID cannot be blank.")
        if not self.client_secret.get_secret_value():
            raise ValueError("OAuth introspection client secret cannot be blank.")
        if not 0 < self.timeout_seconds <= 30:
            raise ValueError("OAuth introspection timeout must be greater than 0 and at most 30.")

    @property
    def protected_resource_metadata_path(self) -> str:
        resource_path = urlsplit(self.resource).path
        return f"/.well-known/oauth-protected-resource{resource_path}"

    @property
    def protected_resource_metadata_url(self) -> str:
        parsed = urlsplit(self.resource)
        return f"{parsed.scheme}://{parsed.netloc}{self.protected_resource_metadata_path}"


class OAuthIntrospectionTokenVerifier:
    """Validate opaque or reference access tokens through RFC 7662 introspection."""

    def __init__(
        self,
        config: OAuthResourceServerConfig,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._config = config
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(config.timeout_seconds),
            follow_redirects=False,
        )
        self._owns_client = client is None

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            response = await self._client.post(
                self._config.introspection_endpoint,
                data={"token": token},
                auth=(
                    self._config.client_id,
                    self._config.client_secret.get_secret_value(),
                ),
                headers={"Accept": "application/json"},
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            logger.warning(
                "mcp_oauth_introspection_failed",
                extra={"error_type": type(error).__name__},
            )
            raise OAuthIntrospectionUnavailable from None

        if not isinstance(payload, dict) or payload.get("active") is not True:
            return None
        subject = payload.get("sub")
        client_id = payload.get("client_id")
        audience = payload.get("aud")
        issuer = payload.get("iss")
        expires_at = payload.get("exp")
        scopes = payload.get("scope")
        if (
            not isinstance(subject, str)
            or not subject
            or not isinstance(client_id, str)
            or not client_id
            or (issuer is not None and issuer != self._config.issuer)
            or not _audience_contains_resource(audience, self._config.resource)
            or isinstance(expires_at, bool)
            or not isinstance(expires_at, (int, float))
            or expires_at <= time.time()
            or not isinstance(scopes, str)
        ):
            return None
        try:
            UUID(subject)
        except ValueError:
            return None
        return AccessToken(
            token=token,
            client_id=client_id,
            scopes=scopes.split(),
            expires_at=int(expires_at),
            resource=self._config.resource,
            subject=subject,
            claims={"iss": issuer},
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


def _audience_contains_resource(audience: object, resource: str) -> bool:
    if isinstance(audience, str):
        return audience == resource
    if isinstance(audience, list):
        return all(isinstance(item, str) for item in audience) and resource in audience
    return False


__all__ = [
    "OAuthIntrospectionTokenVerifier",
    "OAuthIntrospectionUnavailable",
    "OAuthResourceServerConfig",
]
