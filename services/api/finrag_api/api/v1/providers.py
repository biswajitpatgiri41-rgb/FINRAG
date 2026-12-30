"""Credential-safe model provider health endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from finrag_core.authentication.service import AuthenticatedPrincipal
from finrag_core.providers.base import ProviderHealth
from finrag_core.providers.registry import ProviderRegistry

from finrag_api.core.dependencies import get_current_principal, get_provider_registry

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("/nvidia/health", response_model=ProviderHealth)
async def nvidia_health(
    _: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    providers: Annotated[ProviderRegistry, Depends(get_provider_registry)],
) -> ProviderHealth:
    return await providers.health_check("nvidia")
