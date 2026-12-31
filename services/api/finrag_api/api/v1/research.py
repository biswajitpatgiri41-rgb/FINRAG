"""Authenticated workspace-scoped financial research and conversation endpoints."""

# FastAPI dependencies are declared through Depends defaults throughout this router.
# ruff: noqa: B008

from datetime import datetime
from typing import Literal, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from finrag_core.agents.graph import (
    ResearchModelStreamError,
    ResearchModelTimeoutError,
    ResearchOrchestrator,
    TokenCallback,
)
from finrag_core.agents.schemas import ResearchRunResult, ToolExecutionRecord
from finrag_core.authentication.service import AuthenticatedPrincipal, AuthenticationService
from finrag_core.authentication.workspaces import (
    InsufficientWorkspaceRoleError,
    WorkspaceAuthorizationService,
)
from finrag_core.documents.errors import DocumentAccessDeniedError, DocumentNotFoundError
from finrag_core.documents.service import DocumentService
from finrag_core.persistence.models import ChatMessage, ConversationSession, ToolExecution
from finrag_core.persistence.repositories import ConversationRepository
from finrag_core.providers.errors import ProviderError
from finrag_core.retrieval.schemas import EvidenceCitation
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_api.core.dependencies import (
    get_authentication_service,
    get_current_principal,
    get_db_session,
    get_document_service,
    get_research_orchestrator,
    require_authenticated_csrf,
)

router = APIRouter(tags=["research"])
conversation_repository = ConversationRepository()
_MESSAGE_ROLE = TypeAdapter(Literal["system", "user", "assistant", "tool"])
_TOOL_STATUS = TypeAdapter(Literal["pending", "running", "succeeded", "failed"])


class ResearchRequest(BaseModel):
    workspace_id: UUID
    query: str = Field(min_length=1, max_length=4000)
    conversation_id: UUID | None = None
    document_ids: list[UUID] = Field(default_factory=list, max_length=100)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_document_ids(self) -> "ResearchRequest":
        if len(set(self.document_ids)) != len(self.document_ids):
            raise ValueError("document_ids must not contain duplicates")
        return self


class ResearchQuestionRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    conversation_id: UUID | None = None

    model_config = ConfigDict(extra="forbid")


class ConversationSummary(BaseModel):
    id: UUID
    workspace_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(extra="forbid")


class ConversationListResponse(BaseModel):
    items: list[ConversationSummary]
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)

    model_config = ConfigDict(extra="forbid")


class ConversationMessageRead(BaseModel):
    id: UUID
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    sequence_number: int = Field(ge=1)
    created_at: datetime

    model_config = ConfigDict(extra="forbid")


class ToolExecutionRead(BaseModel):
    id: UUID
    tool_name: str
    status: Literal["pending", "running", "succeeded", "failed"]
    arguments: dict[str, object]
    result: dict[str, object] | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    created_at: datetime

    model_config = ConfigDict(extra="forbid")


class ConversationDetailResponse(ConversationSummary):
    messages: list[ConversationMessageRead]
    tool_executions: list[ToolExecutionRead]


class ResearchRead(BaseModel):
    research_id: UUID
    conversation_id: UUID
    workspace_id: UUID
    status: Literal["completed", "insufficient_evidence", "in_progress"]
    answer: str | None = None
    verified_citations: list[EvidenceCitation] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid")


def raise_research_http_error(error: Exception) -> NoReturn:
    if isinstance(error, ResearchModelTimeoutError):
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Research exceeded its time budget",
        ) from error
    if isinstance(error, ResearchModelStreamError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The model response ended before completion",
        ) from error
    if isinstance(error, ProviderError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The configured research model is unavailable",
        ) from error
    if isinstance(error, InsufficientWorkspaceRoleError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace access denied",
        ) from error
    if isinstance(error, SQLAlchemyError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Research persistence is unavailable",
        ) from error
    if isinstance(error, ValueError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    raise error


async def validate_document_scope(
    *,
    session: AsyncSession,
    documents: DocumentService,
    workspace_id: UUID,
    user_id: UUID,
    document_ids: list[UUID],
) -> None:
    for document_id in document_ids:
        try:
            document = await documents.get_document(
                session,
                workspace_id=workspace_id,
                user_id=user_id,
                document_id=document_id,
            )
        except DocumentAccessDeniedError as error:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Workspace access denied",
            ) from error
        except DocumentNotFoundError as error:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found",
            ) from error
        if document.status.value != "ready":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Document is not ready for research",
            )


async def authorize_research_workspace(
    session: AsyncSession,
    *,
    user_id: UUID,
    workspace_id: UUID,
) -> None:
    try:
        await WorkspaceAuthorizationService().authorize(
            session,
            user_id=user_id,
            workspace_id=workspace_id,
        )
    except InsufficientWorkspaceRoleError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace access denied",
        ) from error


async def run_research(
    *,
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    orchestrator: ResearchOrchestrator,
    workspace_id: UUID,
    query: str,
    conversation_id: UUID | None = None,
    document_ids: list[UUID] | None = None,
    on_token: TokenCallback | None = None,
) -> ResearchRunResult:
    try:
        return await orchestrator.run(
            session,
            user_id=principal.user.id,
            workspace_id=workspace_id,
            query=query,
            conversation_id=conversation_id,
            document_ids=document_ids,
            on_token=on_token,
        )
    except (
        ResearchModelTimeoutError,
        ResearchModelStreamError,
        ProviderError,
        InsufficientWorkspaceRoleError,
        SQLAlchemyError,
        ValueError,
    ) as error:
        raise_research_http_error(error)


@router.post("/research", response_model=ResearchRunResult)
async def create_research(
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


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    workspace_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> ConversationListResponse:
    await authorize_research_workspace(
        session,
        user_id=principal.user.id,
        workspace_id=workspace_id,
    )
    items = await conversation_repository.list_for_workspace(
        session,
        workspace_id,
        principal.user.id,
        limit=limit,
        offset=offset,
    )
    return ConversationListResponse(
        items=[_conversation_summary(item) for item in items],
        limit=limit,
        offset=offset,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: UUID,
    workspace_id: UUID,
    limit: int = Query(default=200, ge=1, le=500),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> ConversationDetailResponse:
    await authorize_research_workspace(
        session,
        user_id=principal.user.id,
        workspace_id=workspace_id,
    )
    conversation = await conversation_repository.get(
        session,
        workspace_id,
        principal.user.id,
        conversation_id,
    )
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    messages = await conversation_repository.list_messages(
        session,
        workspace_id=workspace_id,
        user_id=principal.user.id,
        conversation_id=conversation_id,
        limit=limit,
    )
    executions = await conversation_repository.list_tool_executions(
        session,
        workspace_id=workspace_id,
        user_id=principal.user.id,
        conversation_id=conversation_id,
        limit=min(limit, 500),
    )
    return ConversationDetailResponse(
        **_conversation_summary(conversation).model_dump(),
        messages=[_message_read(item) for item in messages],
        tool_executions=[_tool_execution_read(item) for item in executions],
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: UUID,
    workspace_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    auth: AuthenticationService = Depends(get_authentication_service),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    require_authenticated_csrf(request, principal, auth)
    await authorize_research_workspace(
        session,
        user_id=principal.user.id,
        workspace_id=workspace_id,
    )
    deleted = await conversation_repository.soft_delete(
        session,
        workspace_id=workspace_id,
        user_id=principal.user.id,
        conversation_id=conversation_id,
    )
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/research/{research_id}", response_model=ResearchRead)
async def get_research(
    research_id: UUID,
    workspace_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> ResearchRead:
    await authorize_research_workspace(
        session,
        user_id=principal.user.id,
        workspace_id=workspace_id,
    )
    conversation = await conversation_repository.get(
        session,
        workspace_id,
        principal.user.id,
        research_id,
    )
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Research not found")
    messages = await conversation_repository.list_messages(
        session,
        workspace_id=workspace_id,
        user_id=principal.user.id,
        conversation_id=research_id,
    )
    executions = await conversation_repository.list_tool_executions(
        session,
        workspace_id=workspace_id,
        user_id=principal.user.id,
        conversation_id=research_id,
    )
    answer = next(
        (
            message.content
            for message in reversed(messages)
            if message.message_metadata.get("research_message_kind") == "assistant_final"
        ),
        None,
    )
    citations: dict[UUID, EvidenceCitation] = {}
    for execution in executions:
        if execution.result_json is None:
            continue
        record = ToolExecutionRecord.model_validate(execution.result_json)
        if record.result is not None:
            for citation in record.result.verified_citations:
                citations[citation.chunk_id] = citation
    return ResearchRead(
        research_id=research_id,
        conversation_id=research_id,
        workspace_id=workspace_id,
        status=(
            "in_progress"
            if answer is None
            else "completed"
            if citations
            else "insufficient_evidence"
        ),
        answer=answer,
        verified_citations=list(citations.values()),
    )


def _conversation_summary(conversation: ConversationSession) -> ConversationSummary:
    return ConversationSummary(
        id=conversation.id,
        workspace_id=conversation.workspace_id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
    )


def _message_read(message: ChatMessage) -> ConversationMessageRead:
    return ConversationMessageRead(
        id=message.id,
        role=_MESSAGE_ROLE.validate_python(message.role),
        content=message.content,
        sequence_number=message.sequence_number,
        created_at=message.created_at,
    )


def _tool_execution_read(execution: ToolExecution) -> ToolExecutionRead:
    return ToolExecutionRead(
        id=execution.id,
        tool_name=execution.tool_name,
        status=_TOOL_STATUS.validate_python(execution.status),
        arguments=execution.arguments_json,
        result=execution.result_json,
        duration_ms=execution.duration_ms,
        created_at=execution.created_at,
    )
