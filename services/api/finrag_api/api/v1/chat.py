"""Authenticated chat and document-scoped research endpoints."""

# FastAPI dependencies are declared through Depends defaults throughout this router.
# ruff: noqa: B008

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from finrag_core.agents.graph import ResearchOrchestrator
from finrag_core.agents.schemas import ResearchRunResult
from finrag_core.authentication.service import AuthenticatedPrincipal, AuthenticationService
from finrag_core.documents.service import DocumentService
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import StreamingResponse

from finrag_api.api.v1.research import (
    ResearchQuestionRequest,
    ResearchRequest,
    run_research,
    validate_document_scope,
)
from finrag_api.core.dependencies import (
    get_authentication_service,
    get_current_principal,
    get_db_session,
    get_document_service,
    get_research_orchestrator,
    require_authenticated_csrf,
)

router = APIRouter(tags=["chat"])
logger = logging.getLogger(__name__)


@router.post("/chat", response_model=ResearchRunResult)
async def chat(
    body: ResearchRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    auth: AuthenticationService = Depends(get_authentication_service),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
    orchestrator: ResearchOrchestrator = Depends(get_research_orchestrator),
) -> ResearchRunResult:
    require_authenticated_csrf(request, principal, auth)
    if body.document_ids:
        await validate_document_scope(
            session=session,
            documents=documents,
            workspace_id=body.workspace_id,
            user_id=principal.user.id,
            document_ids=body.document_ids,
        )
    return await run_research(
        session=session,
        principal=principal,
        orchestrator=orchestrator,
        workspace_id=body.workspace_id,
        query=body.query,
        conversation_id=body.conversation_id,
        document_ids=body.document_ids or None,
    )


@router.post("/chat/stream")
async def chat_stream(
    body: ResearchRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    auth: AuthenticationService = Depends(get_authentication_service),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
    orchestrator: ResearchOrchestrator = Depends(get_research_orchestrator),
) -> StreamingResponse:
    require_authenticated_csrf(request, principal, auth)
    if body.document_ids:
        await validate_document_scope(
            session=session,
            documents=documents,
            workspace_id=body.workspace_id,
            user_id=principal.user.id,
            document_ids=body.document_ids,
        )

    async def events() -> AsyncIterator[bytes]:
        queue: asyncio.Queue[tuple[str, object] | None] = asyncio.Queue()

        async def emit_token(token: str) -> None:
            await queue.put(("token", {"token": token}))

        async def execute() -> None:
            try:
                result = await run_research(
                    session=session,
                    principal=principal,
                    orchestrator=orchestrator,
                    workspace_id=body.workspace_id,
                    query=body.query,
                    conversation_id=body.conversation_id,
                    document_ids=body.document_ids or None,
                    on_token=emit_token,
                )
                await queue.put(("complete", result.model_dump(mode="json")))
            except HTTPException as error:
                await queue.put(
                    (
                        "error",
                        {"status": error.status_code, "detail": error.detail},
                    )
                )
            except Exception as error:  # noqa: BLE001 - prevent provider internals leaking over SSE
                logger.error(
                    "Research stream failed",
                    extra={
                        "workspace_id": str(body.workspace_id),
                        "error_type": type(error).__name__,
                    },
                )
                await queue.put(
                    (
                        "error",
                        {
                            "status": 500,
                            "detail": "Research could not be completed. Try again.",
                        },
                    )
                )
            finally:
                await queue.put(None)

        task = asyncio.create_task(execute())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield b": keep-alive\n\n"
                    continue
                if item is None:
                    break
                event_name, payload = item
                event = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                yield f"event: {event_name}\ndata: {event}\n\n".encode()
        finally:
            if not task.done():
                task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/workspaces/{workspace_id}/documents/{document_id}/research",
    response_model=ResearchRunResult,
)
async def research_document(
    workspace_id: UUID,
    document_id: UUID,
    body: ResearchQuestionRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    auth: AuthenticationService = Depends(get_authentication_service),
    session: AsyncSession = Depends(get_db_session),
    documents: DocumentService = Depends(get_document_service),
    orchestrator: ResearchOrchestrator = Depends(get_research_orchestrator),
) -> ResearchRunResult:
    require_authenticated_csrf(request, principal, auth)
    await validate_document_scope(
        session=session,
        documents=documents,
        workspace_id=workspace_id,
        user_id=principal.user.id,
        document_ids=[document_id],
    )
    return await run_research(
        session=session,
        principal=principal,
        orchestrator=orchestrator,
        workspace_id=workspace_id,
        query=body.query,
        conversation_id=body.conversation_id,
        document_ids=[document_id],
    )
