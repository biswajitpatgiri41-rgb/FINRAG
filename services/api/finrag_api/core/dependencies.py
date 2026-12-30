"""FastAPI dependency providers for services and repositories."""

# FastAPI dependencies are declared through Depends defaults in this module.
# ruff: noqa: B008

from collections.abc import AsyncIterator
from hmac import compare_digest

from fastapi import Depends, HTTPException, Request, status
from finrag_core.authentication.service import (
    AuthenticatedPrincipal,
    AuthenticationService,
)
from finrag_core.persistence.database import Database
from finrag_core.providers.registry import ProviderRegistry
from sqlalchemy.ext.asyncio import AsyncSession


def get_database(request: Request) -> Database:
    database = getattr(request.app.state, "database", None)
    if not isinstance(database, Database):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured",
        )
    return database


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    database = get_database(request)
    async with database.session_factory() as session:
        try:
            yield session
        except BaseException:
            await session.rollback()
            raise


def get_authentication_service(request: Request) -> AuthenticationService:
    service = getattr(request.app.state, "authentication_service", None)
    if not isinstance(service, AuthenticationService):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured",
        )
    return service


def get_provider_registry(request: Request) -> ProviderRegistry:
    registry = getattr(request.app.state, "provider_registry", None)
    if not isinstance(registry, ProviderRegistry):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Model provider gateway is unavailable",
        )
    return registry


async def get_current_principal(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    auth_service: AuthenticationService = Depends(get_authentication_service),
) -> AuthenticatedPrincipal:
    principal = await auth_service.resolve_access_token(
        session, request.cookies.get("finrag_access")
    )
    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Cookie"},
        )
    return principal


def require_same_origin(request: Request) -> None:
    from finrag_api.core.config import get_settings

    origin = request.headers.get("origin", "").rstrip("/")
    if not origin or not compare_digest(origin, get_settings().web_origin.rstrip("/")):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed",
        )
