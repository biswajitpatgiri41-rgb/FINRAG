"""Workspace-authorized model token and cost summaries."""

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from finrag_core.authentication.schemas import WorkspaceRole
from finrag_core.authentication.service import AuthenticatedPrincipal
from finrag_core.authentication.workspaces import (
    InsufficientWorkspaceRoleError,
    WorkspaceAuthorizationService,
)
from finrag_core.persistence.usage import ModelUsageRepository, WorkspaceUsageSummary
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_api.core.dependencies import get_current_principal, get_db_session

router = APIRouter(prefix="/workspaces/{workspace_id}/usage", tags=["usage"])


@router.get("", response_model=WorkspaceUsageSummary)
async def workspace_usage(
    workspace_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> WorkspaceUsageSummary:
    try:
        await WorkspaceAuthorizationService().authorize(
            session,
            user_id=principal.user.id,
            workspace_id=workspace_id,
            allowed_roles={WorkspaceRole.OWNER, WorkspaceRole.ADMIN},
        )
    except InsufficientWorkspaceRoleError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace administrator access is required",
        ) from None
    return await ModelUsageRepository().summarize(
        session,
        workspace_id=workspace_id,
        since=datetime.now(UTC) - timedelta(days=days),
    )
