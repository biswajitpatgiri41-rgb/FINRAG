"""Workspace-authorized report job creation from completed, cited research turns."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.agents.schemas import ToolExecutionRecord
from finrag_core.authentication.schemas import WorkspaceRole
from finrag_core.authentication.workspaces import (
    WorkspaceAuthorizationService,
)
from finrag_core.persistence.models import (
    ChatMessage,
    ConversationSession,
    ResearchReport,
    ToolExecution,
)
from finrag_core.persistence.reporting import ReportRepository
from finrag_core.reports.schemas import ReportCreateOptions


class ReportSourceNotFoundError(LookupError):
    """The requested conversation is absent from the authorized workspace."""


class ReportAnswerMissingError(ValueError):
    """A report requires a completed research answer."""


class ReportEvidenceMissingError(ValueError):
    """A report requires citations verified by an earlier research tool call."""


async def enqueue_report(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    conversation_id: UUID,
    user_id: UUID,
    options: ReportCreateOptions,
) -> ResearchReport:
    """Validate a completed cited turn and persist an immutable report-job snapshot."""
    await WorkspaceAuthorizationService().authorize(
        session,
        user_id=user_id,
        workspace_id=workspace_id,
        allowed_roles={
            WorkspaceRole.OWNER,
            WorkspaceRole.ADMIN,
            WorkspaceRole.RESEARCHER,
        },
    )

    conversation = await session.scalar(
        select(ConversationSession.id).where(
            ConversationSession.workspace_id == workspace_id,
            ConversationSession.id == conversation_id,
            ConversationSession.deleted_at.is_(None),
        )
    )
    if conversation is None:
        raise ReportSourceNotFoundError("Conversation not found.")

    messages = await session.scalars(
        select(ChatMessage)
        .where(
            ChatMessage.workspace_id == workspace_id,
            ChatMessage.conversation_session_id == conversation_id,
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
        raise ReportAnswerMissingError("A completed research answer is required.")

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
        raise ReportAnswerMissingError("The completed research turn could not be identified.")

    executions = await session.scalars(
        select(ToolExecution)
        .where(
            ToolExecution.workspace_id == workspace_id,
            ToolExecution.conversation_session_id == conversation_id,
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
        raise ReportEvidenceMissingError("Verified source citations are required.")

    return await ReportRepository().create(
        session,
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        source_answer_message_id=answer_message.id,
        source_tool_execution_ids=source_execution_ids,
        user_id=user_id,
        options=options,
    )
