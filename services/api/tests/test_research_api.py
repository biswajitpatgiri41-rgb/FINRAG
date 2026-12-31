import asyncio
from collections.abc import AsyncGenerator
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi import HTTPException, Request
from finrag_api.api.v1.chat import chat_stream
from finrag_api.api.v1.research import ResearchRequest, authorize_research_workspace, run_research
from finrag_api.main import app
from finrag_core.agents.graph import ResearchOrchestrator
from finrag_core.agents.schemas import ResearchRunResult
from finrag_core.authentication.service import AuthenticatedPrincipal, AuthenticationService
from finrag_core.authentication.workspaces import InsufficientWorkspaceRoleError
from finrag_core.documents.service import DocumentService
from sqlalchemy.ext.asyncio import AsyncSession

USER_ID = UUID("00000000-0000-0000-0000-000000000001")
WORKSPACE_ID = UUID("00000000-0000-0000-0000-000000000002")


def test_research_and_conversation_routes_are_registered() -> None:
    paths = app.openapi()["paths"]

    assert "post" in paths["/api/v1/research"]
    assert "post" in paths["/api/v1/chat"]
    assert "post" in paths["/api/v1/chat/stream"]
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


@pytest.mark.asyncio
async def test_chat_stream_emits_tokens_and_persisted_result(monkeypatch) -> None:
    async def run_research(*, on_token, **kwargs):
        await on_token("Revenue increased.")
        return ResearchRunResult(
            conversation_id=UUID("00000000-0000-0000-0000-000000000003"),
            status="completed",
            answer="Revenue increased.",
            tool_history=[],
            verified_citations=[],
            iterations=1,
            model_provider="nvidia",
            model_name="qwen/qwen4-35b-a3b",
        )

    monkeypatch.setattr("finrag_api.api.v1.chat.require_authenticated_csrf", lambda *args: None)
    monkeypatch.setattr("finrag_api.api.v1.chat.run_research", run_research)
    response = await chat_stream(
        body=ResearchRequest(workspace_id=WORKSPACE_ID, query="How did revenue change?"),
        request=cast(Request, object()),
        principal=cast(AuthenticatedPrincipal, object()),
        auth=cast(AuthenticationService, object()),
        session=cast(AsyncSession, object()),
        documents=cast(DocumentService, object()),
        orchestrator=cast(ResearchOrchestrator, object()),
    )

    iterator = cast(AsyncGenerator[bytes], response.body_iterator)
    events = [chunk async for chunk in iterator]
    stream = b"".join(events).decode()
    assert 'event: token\ndata: {"token":"Revenue increased."}' in stream
    assert "event: complete" in stream
    assert '"answer":"Revenue increased."' in stream


@pytest.mark.asyncio
async def test_research_wrapper_forwards_token_callback() -> None:
    callback = AsyncMock()
    session = cast(AsyncSession, object())
    result = ResearchRunResult(
        conversation_id=UUID("00000000-0000-0000-0000-000000000003"),
        status="completed",
        answer="Revenue increased.",
        tool_history=[],
        verified_citations=[],
        iterations=1,
        model_provider="nvidia",
        model_name="qwen/qwen4-35b-a3b",
    )
    run = AsyncMock(return_value=result)
    orchestrator = cast(ResearchOrchestrator, SimpleNamespace(run=run))
    principal = cast(
        AuthenticatedPrincipal,
        SimpleNamespace(user=SimpleNamespace(id=USER_ID)),
    )

    await run_research(
        session=session,
        principal=principal,
        orchestrator=orchestrator,
        workspace_id=WORKSPACE_ID,
        query="How did revenue change?",
        on_token=callback,
    )

    run.assert_awaited_once_with(
        session,
        user_id=USER_ID,
        workspace_id=WORKSPACE_ID,
        query="How did revenue change?",
        conversation_id=None,
        document_ids=None,
        on_token=callback,
    )


@pytest.mark.asyncio
async def test_chat_stream_cancels_research_when_client_disconnects(monkeypatch) -> None:
    cancelled = asyncio.Event()
    continue_research = asyncio.Event()

    async def run_research(*, on_token, **kwargs):
        await on_token("Partial answer")
        try:
            await continue_research.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr("finrag_api.api.v1.chat.require_authenticated_csrf", lambda *args: None)
    monkeypatch.setattr("finrag_api.api.v1.chat.run_research", run_research)
    response = await chat_stream(
        body=ResearchRequest(workspace_id=WORKSPACE_ID, query="Summarize cash flow"),
        request=cast(Request, object()),
        principal=cast(AuthenticatedPrincipal, object()),
        auth=cast(AuthenticationService, object()),
        session=cast(AsyncSession, object()),
        documents=cast(DocumentService, object()),
        orchestrator=cast(ResearchOrchestrator, object()),
    )

    iterator = cast(AsyncGenerator[bytes], response.body_iterator)
    first_event = await anext(iterator)
    assert b"event: token" in first_event
    await iterator.aclose()
    assert cancelled.is_set()
