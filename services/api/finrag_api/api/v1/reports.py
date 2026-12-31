"""Workspace-authorized report generation, status, retry, and download endpoints."""

from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from finrag_core.agents.schemas import ToolExecutionRecord
from finrag_core.authentication.service import AuthenticatedPrincipal, AuthenticationService
from finrag_core.authentication.workspaces import (
    InsufficientWorkspaceRoleError,
    WorkspaceAuthorizationService,
)
from finrag_core.documents.service import DocumentService
from finrag_core.documents.storage import make_workspace_report_storage_key
from finrag_core.persistence.models import ChatMessage, ResearchReport, ToolExecution
from finrag_core.persistence.reporting import ReportRepository
from finrag_core.reports.schemas import (
    ReportCreateOptions,
    ReportFormat,
    ReportFormatStatus,
    ReportRead,
    ReportStatus,
    ReportType,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_api.api.v1.research import conversation_repository
from finrag_api.core.dependencies import (
    get_authentication_service,
    get_current_principal,
    get_db_session,
    get_document_service,
    require_authenticated_csrf,
)

router = APIRouter(prefix="/workspaces/{workspace_id}/reports", tags=["reports"])
report_repository = ReportRepository()
_REPORT_CONTENT_TYPES = {
    ReportFormat.PDF: "application/pdf",
    ReportFormat.DOCX: ("application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ReportFormat.XLSX: ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}


class ReportCreateRequest(BaseModel):
    conversation_id: UUID
    options: ReportCreateOptions

    model_config = ConfigDict(extra="forbid")


class ReportListResponse(BaseModel):
    items: list[ReportRead]
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)

    model_config = ConfigDict(extra="forbid")


async def _authorize_workspace(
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
    except InsufficientWorkspaceRoleError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace access denied",
        ) from None


def _report_read(report: ResearchReport) -> ReportRead:
    formats: list[ReportFormatStatus] = []
    for report_format in ReportFormat:
        artifact = report.artifact_metadata.get(report_format.value)
        if isinstance(artifact, dict):
            formats.append(
                ReportFormatStatus(
                    format=report_format,
                    byte_size=int(artifact["byte_size"]),
                    checksum_sha256=str(artifact["checksum_sha256"]),
                )
            )
    requested = report.request_json.get("formats", [])
    if not isinstance(requested, list):
        raise TypeError("Persisted report formats are invalid")
    return ReportRead(
        id=report.id,
        workspace_id=report.workspace_id,
        conversation_id=report.conversation_id,
        title=report.title,
        report_type=ReportType(report.report_type),
        status=ReportStatus(report.status),
        requested_formats=[ReportFormat(item) for item in requested],
        available_formats=formats,
        attempt_count=report.attempt_count,
        failure_code=report.failure_code,
        created_at=report.created_at,
        generated_at=report.generated_at,
    )


@router.post("", response_model=ReportRead, status_code=status.HTTP_202_ACCEPTED)
async def create_report(
    workspace_id: UUID,
    body: ReportCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    auth: Annotated[AuthenticationService, Depends(get_authentication_service)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReportRead:
    require_authenticated_csrf(request, principal, auth)
    await _authorize_workspace(
        session,
        user_id=principal.user.id,
        workspace_id=workspace_id,
    )
    conversation = await conversation_repository.get(
        session,
        workspace_id,
        principal.user.id,
        body.conversation_id,
    )
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    messages = await session.scalars(
        select(ChatMessage)
        .where(
            ChatMessage.workspace_id == workspace_id,
            ChatMessage.conversation_session_id == body.conversation_id,
            ChatMessage.role.in_({"user", "assistant"}),
        )
        .order_by(ChatMessage.sequence_number.desc())
        .limit(500)
    )
    turn_messages = list(messages)
    answer_message = next(
        (
            item
            for item in turn_messages
            if item.message_metadata.get("research_message_kind") == "assistant_final"
        ),
        None,
    )
    if answer_message is None or not answer_message.content.strip():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A completed research answer is required before generating a report",
        )
    user_message = next(
        (
            item
            for item in turn_messages
            if item.sequence_number < answer_message.sequence_number
            and item.message_metadata.get("research_message_kind") == "user"
        ),
        None,
    )
    if user_message is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The completed research turn could not be identified",
        )
    executions = await session.scalars(
        select(ToolExecution)
        .where(
            ToolExecution.workspace_id == workspace_id,
            ToolExecution.conversation_session_id == body.conversation_id,
            ToolExecution.created_at >= user_message.created_at,
            ToolExecution.created_at <= answer_message.created_at,
        )
        .order_by(ToolExecution.created_at, ToolExecution.id)
        .limit(500)
    )
    source_execution_ids: list[UUID] = []
    has_verified_citations = False
    for execution in executions:
        if execution.result_json is None:
            continue
        record = ToolExecutionRecord.model_validate(execution.result_json)
        source_execution_ids.append(execution.id)
        has_verified_citations = has_verified_citations or bool(
            record.status == "succeeded"
            and record.result is not None
            and record.result.verified_citations
        )
    if not has_verified_citations:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Verified source citations are required before generating a report",
        )
    report = await report_repository.create(
        session,
        workspace_id=workspace_id,
        conversation_id=body.conversation_id,
        source_answer_message_id=answer_message.id,
        source_tool_execution_ids=source_execution_ids,
        user_id=principal.user.id,
        options=body.options,
    )
    return _report_read(report)


@router.get("", response_model=ReportListResponse)
async def list_reports(
    workspace_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReportListResponse:
    await _authorize_workspace(
        session,
        user_id=principal.user.id,
        workspace_id=workspace_id,
    )
    reports = await report_repository.list_for_workspace(
        session,
        workspace_id=workspace_id,
        limit=limit,
        offset=offset,
    )
    return ReportListResponse(
        items=[_report_read(report) for report in reports],
        limit=limit,
        offset=offset,
    )


@router.get("/{report_id}", response_model=ReportRead)
async def get_report(
    workspace_id: UUID,
    report_id: UUID,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReportRead:
    await _authorize_workspace(
        session,
        user_id=principal.user.id,
        workspace_id=workspace_id,
    )
    report = await report_repository.get(
        session,
        workspace_id=workspace_id,
        report_id=report_id,
    )
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    return _report_read(report)


@router.post("/{report_id}/retry", response_model=ReportRead)
async def retry_report(
    workspace_id: UUID,
    report_id: UUID,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    auth: Annotated[AuthenticationService, Depends(get_authentication_service)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReportRead:
    require_authenticated_csrf(request, principal, auth)
    await _authorize_workspace(
        session,
        user_id=principal.user.id,
        workspace_id=workspace_id,
    )
    try:
        report = await report_repository.retry(
            session,
            workspace_id=workspace_id,
            report_id=report_id,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    return _report_read(report)


@router.get("/{report_id}/download/{report_format}")
async def download_report(
    workspace_id: UUID,
    report_id: UUID,
    report_format: ReportFormat,
    principal: Annotated[AuthenticatedPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    documents: Annotated[DocumentService, Depends(get_document_service)],
) -> Response:
    await _authorize_workspace(
        session,
        user_id=principal.user.id,
        workspace_id=workspace_id,
    )
    report = await report_repository.get(
        session,
        workspace_id=workspace_id,
        report_id=report_id,
    )
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    artifact = report.artifact_metadata.get(report_format.value)
    if report.status != ReportStatus.COMPLETED or not isinstance(artifact, dict):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The requested report export is not available",
        )
    attempt_count = int(artifact.get("attempt_count", 0))
    expected_key = make_workspace_report_storage_key(
        workspace_id,
        report_id,
        report_format.value,
        attempt_count,
    )
    if artifact.get("storage_key") != expected_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The report export metadata is invalid",
        )
    byte_size = artifact.get("byte_size")
    if not isinstance(byte_size, int) or byte_size < 0:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The report export metadata is invalid",
        )
    filename = quote(f"{report.title}.{report_format.value}", safe="")
    return StreamingResponse(
        documents.storage.read_chunks(expected_key),
        media_type=_REPORT_CONTENT_TYPES[report_format],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "Content-Length": str(byte_size),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
