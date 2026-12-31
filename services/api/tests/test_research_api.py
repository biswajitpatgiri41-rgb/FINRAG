from typing import cast
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import HTTPException
from finrag_api.api.v1.research import authorize_research_workspace
from finrag_api.main import app
from finrag_core.authentication.workspaces import InsufficientWorkspaceRoleError
from sqlalchemy.ext.asyncio import AsyncSession

USER_ID = UUID("00000000-0000-0000-0000-000000000001")
WORKSPACE_ID = UUID("00000000-0000-0000-0000-000000000002")


def test_research_and_conversation_routes_are_registered() -> None:
    paths = app.openapi()["paths"]

    assert "post" in paths["/api/v1/research"]
    assert "post" in paths["/api/v1/chat"]
    assert "get" in paths["/api/v1/conversations"]
    assert {"get", "delete"} <= set(paths["/api/v1/conversations/{conversation_id}"])
    assert "post" in paths["/api/v1/workspaces/{workspace_id}/documents/{document_id}/research"]
    assert "get" in paths["/api/v1/research/{research_id}"]


@pytest.mark.asyncio
async def test_research_workspace_authorization_checks_membership(monkeypatch) -> None:
    authorize = AsyncMock()
    monkeypatch.setattr(
        "finrag_api.api.v1.research.WorkspaceAuthorizationService.authorize",
        authorize,
    )
    session = cast(AsyncSession, object())

    await authorize_research_workspace(
        session,
        user_id=USER_ID,
        workspace_id=WORKSPACE_ID,
    )

    authorize.assert_awaited_once_with(
        session,
        user_id=USER_ID,
        workspace_id=WORKSPACE_ID,
    )


@pytest.mark.asyncio
async def test_research_workspace_authorization_denies_nonmembers(monkeypatch) -> None:
    authorize = AsyncMock(side_effect=InsufficientWorkspaceRoleError())
    monkeypatch.setattr(
        "finrag_api.api.v1.research.WorkspaceAuthorizationService.authorize",
        authorize,
    )

    with pytest.raises(HTTPException) as error:
        await authorize_research_workspace(
            cast(AsyncSession, object()),
            user_id=USER_ID,
            workspace_id=WORKSPACE_ID,
        )

    assert error.value.status_code == 403
    assert error.value.detail == "Workspace access denied"
