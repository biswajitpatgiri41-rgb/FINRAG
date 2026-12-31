"""Authenticated chat and document-scoped research endpoints."""

# FastAPI dependencies are declared through Depends defaults throughout this router.
# ruff: noqa: B008

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from finrag_core.agents.graph import ResearchOrchestrator
from finrag_core.agents.schemas import ResearchRunResult
from finrag_core.authentication.service import AuthenticatedPrincipal, AuthenticationService
from finrag_core.documents.service import DocumentService
from sqlalchemy.ext.asyncio import AsyncSession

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
