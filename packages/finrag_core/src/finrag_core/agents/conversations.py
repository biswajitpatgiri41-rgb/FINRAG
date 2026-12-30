"""Workspace-authorized conversation restoration and research execution persistence."""

from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.agents.schemas import ToolExecutionRecord
from finrag_core.authentication.schemas import WorkspaceRole
from finrag_core.authentication.workspaces import (
    InsufficientWorkspaceRoleError,
    WorkspaceAuthorizationService,
)
from finrag_core.persistence.models import ChatMessage, ConversationSession, ToolExecution
from finrag_core.providers.base import ChatMessage as ProviderMessage


class ResearchConversationNotFoundError(LookupError):
    """Raised when a conversation is missing or is not accessible to this principal."""


class ResearchConversationCorruptionError(ValueError):
    """Raised when persisted conversation content cannot be restored safely."""


@dataclass(frozen=True)
class ConversationTurn:
    conversation_id: UUID
    history: list[ProviderMessage]


class ResearchConversationStore:
    def __init__(
        self,
        authorization: WorkspaceAuthorizationService | None = None,
    ) -> None:
        self._authorization = authorization or WorkspaceAuthorizationService()

    async def open_turn(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        workspace_id: UUID,
        query: str,
        conversation_id: UUID | None = None,
        history_limit: int = 40,
    ) -> ConversationTurn:
        if not 1 <= history_limit <= 200:
            raise ValueError("history_limit must be between 1 and 200")
        await self._authorize_workspace(session, user_id=user_id, workspace_id=workspace_id)

        if conversation_id is None:
            conversation = ConversationSession(
                id=uuid4(),
                workspace_id=workspace_id,
                owner_user_id=user_id,
                title=query.strip()[:300] or "New research",
            )
            session.add(conversation)
            await session.commit()
        else:
            existing_conversation = await session.scalar(
                select(ConversationSession)
                .where(
                    ConversationSession.id == conversation_id,
                    ConversationSession.workspace_id == workspace_id,
                    ConversationSession.deleted_at.is_(None),
                )
                .with_for_update()
            )
            if existing_conversation is None:
                raise ResearchConversationNotFoundError
            conversation = existing_conversation

        history_rows = await session.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.workspace_id == workspace_id,
                ChatMessage.conversation_session_id == conversation.id,
                ChatMessage.message_metadata["research_message_kind"]
                .as_string()
                .in_(("user", "assistant_final")),
            )
            .order_by(ChatMessage.sequence_number.desc())
            .limit(history_limit)
        )
        history: list[ProviderMessage] = []
        for row in reversed(list(history_rows)):
            raw_message = row.message_metadata.get("provider_message")
            if not isinstance(raw_message, dict):
                raise ResearchConversationCorruptionError(
                    "Persisted conversation message is missing its provider payload."
                )
            history.append(ProviderMessage.model_validate(raw_message))

        user_message = ProviderMessage(role="user", content=query)
        await self._append_message(
            session,
            workspace_id=workspace_id,
            conversation_id=conversation.id,
            message=user_message,
            message_kind="user",
        )
        return ConversationTurn(conversation_id=conversation.id, history=history)

    async def authorize_conversation(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        workspace_id: UUID,
        conversation_id: UUID,
    ) -> ConversationSession:
        await self._authorize_workspace(session, user_id=user_id, workspace_id=workspace_id)
        conversation = await session.scalar(
            select(ConversationSession).where(
                ConversationSession.id == conversation_id,
                ConversationSession.workspace_id == workspace_id,
                ConversationSession.deleted_at.is_(None),
            )
        )
        if conversation is None:
            raise ResearchConversationNotFoundError
        return conversation

    async def _authorize_workspace(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        workspace_id: UUID,
    ) -> None:
        try:
            await self._authorization.authorize(
                session,
                user_id=user_id,
                workspace_id=workspace_id,
                allowed_roles=set(WorkspaceRole),
            )
        except InsufficientWorkspaceRoleError as error:
            raise ResearchConversationNotFoundError from error

    async def restore_history(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        workspace_id: UUID,
        conversation_id: UUID,
        history_limit: int = 40,
    ) -> list[ProviderMessage]:
        if not 1 <= history_limit <= 200:
            raise ValueError("history_limit must be between 1 and 200")
        await self.authorize_conversation(
            session,
            user_id=user_id,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        rows = await session.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.workspace_id == workspace_id,
                ChatMessage.conversation_session_id == conversation_id,
                ChatMessage.message_metadata["research_message_kind"]
                .as_string()
                .in_(("user", "assistant_final")),
            )
            .order_by(ChatMessage.sequence_number.desc())
            .limit(history_limit)
        )
        messages: list[ProviderMessage] = []
        for row in reversed(list(rows)):
            raw_message = row.message_metadata.get("provider_message")
            if not isinstance(raw_message, dict):
                raise ResearchConversationCorruptionError(
                    "Persisted conversation message is missing its provider payload."
                )
            messages.append(ProviderMessage.model_validate(raw_message))
        return messages

    async def restore_tool_history(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        workspace_id: UUID,
        conversation_id: UUID,
        history_limit: int = 100,
    ) -> list[ToolExecutionRecord]:
        if not 1 <= history_limit <= 500:
            raise ValueError("history_limit must be between 1 and 500")
        await self.authorize_conversation(
            session,
            user_id=user_id,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
        )
        rows = await session.scalars(
            select(ToolExecution)
            .where(
                ToolExecution.workspace_id == workspace_id,
                ToolExecution.conversation_session_id == conversation_id,
            )
            .order_by(ToolExecution.created_at.asc(), ToolExecution.id.asc())
            .limit(history_limit)
        )
        records: list[ToolExecutionRecord] = []
        for row in rows:
            if row.result_json is None:
                continue
            records.append(ToolExecutionRecord.model_validate(row.result_json))
        return records

    async def persist_assistant_tool_calls(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        message: ProviderMessage,
    ) -> None:
        await self._append_message(
            session,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            message=message,
            message_kind="assistant_tool_calls",
        )

    async def persist_tool_execution(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        tool_name: str,
        status: str,
        arguments: dict[str, object],
        result: dict[str, object],
        duration_ms: int,
        tool_call_id: str,
    ) -> None:
        db_status = "succeeded" if status in {"succeeded", "insufficient_evidence"} else "failed"
        session.add(
            ToolExecution(
                workspace_id=workspace_id,
                conversation_session_id=conversation_id,
                tool_name=tool_name[:120],
                status=db_status,
                arguments_json=arguments,
                result_json=result,
                duration_ms=duration_ms,
            )
        )
        tool_message = ProviderMessage(
            role="tool",
            name=tool_name,
            tool_call_id=tool_call_id,
            content=json.dumps(result, ensure_ascii=True, separators=(",", ":"), sort_keys=True),
        )
        await self._append_message(
            session,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            message=tool_message,
            message_kind="tool_result",
            commit=False,
            metadata={"tool_call_id": tool_call_id, "tool_name": tool_name},
        )
        await session.commit()

    async def persist_assistant_final(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        answer: str,
    ) -> None:
        await self._append_message(
            session,
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            message=ProviderMessage(role="assistant", content=answer),
            message_kind="assistant_final",
        )

    async def _append_message(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        message: ProviderMessage,
        message_kind: str,
        commit: bool = True,
        metadata: dict[str, object] | None = None,
    ) -> None:
        conversation = await session.scalar(
            select(ConversationSession)
            .where(
                ConversationSession.id == conversation_id,
                ConversationSession.workspace_id == workspace_id,
                ConversationSession.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if conversation is None:
            raise ResearchConversationNotFoundError
        current_max = await session.scalar(
            select(func.max(ChatMessage.sequence_number)).where(
                ChatMessage.workspace_id == workspace_id,
                ChatMessage.conversation_session_id == conversation_id,
            )
        )
        message_metadata: dict[str, object] = {
            "research_message_kind": message_kind,
            "provider_message": message.model_dump(mode="json"),
        }
        if metadata:
            message_metadata.update(metadata)
        session.add(
            ChatMessage(
                workspace_id=workspace_id,
                conversation_session_id=conversation_id,
                role=message.role,
                content=message.content or "",
                sequence_number=(current_max or 0) + 1,
                message_metadata=message_metadata,
            )
        )
        if commit:
            await session.commit()
