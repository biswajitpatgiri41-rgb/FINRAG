from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, JSONDocument, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin


class ConversationSession(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "conversation_sessions"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_conversation_sessions_workspace_id"),
        Index("ix_conversation_sessions_workspace_updated", "workspace_id", "updated_at"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    owner_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False, default="New research")

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="conversation_session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="ChatMessage.conversation_session_id",
        order_by="ChatMessage.sequence_number",
    )
    tool_executions: Mapped[list["ToolExecution"]] = relationship(
        back_populates="conversation_session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="ToolExecution.conversation_session_id",
    )
    artifacts: Mapped[list["ResearchArtifact"]] = relationship(
        back_populates="conversation_session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="ResearchArtifact.conversation_session_id",
    )


class ChatMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_session_id"],
            ["conversation_sessions.workspace_id", "conversation_sessions.id"],
            ondelete="CASCADE",
            name="fk_chat_messages_workspace_session",
        ),
        UniqueConstraint(
            "conversation_session_id", "sequence_number", name="uq_chat_messages_sequence"
        ),
        CheckConstraint(
            "role IN ('system', 'user', 'assistant', 'tool')", name="ck_chat_messages_role"
        ),
        Index("ix_chat_messages_workspace_created", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    conversation_session_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    message_metadata: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict
    )

    conversation_session: Mapped[ConversationSession] = relationship(
        back_populates="messages", foreign_keys=[conversation_session_id]
    )


class ToolExecution(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tool_executions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_session_id"],
            ["conversation_sessions.workspace_id", "conversation_sessions.id"],
            ondelete="CASCADE",
            name="fk_tool_executions_workspace_session",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed')",
            name="ck_tool_executions_status",
        ),
        CheckConstraint(
            "duration_ms IS NULL OR duration_ms >= 0",
            name="ck_tool_executions_nonnegative_duration",
        ),
        Index("ix_tool_executions_workspace_created", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    conversation_session_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    tool_name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    arguments_json: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict
    )
    result_json: Mapped[dict[str, object] | None] = mapped_column(JSONDocument, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    conversation_session: Mapped[ConversationSession | None] = relationship(
        back_populates="tool_executions", foreign_keys=[conversation_session_id]
    )


class ResearchArtifact(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "research_artifacts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_session_id"],
            ["conversation_sessions.workspace_id", "conversation_sessions.id"],
            ondelete="CASCADE",
            name="fk_research_artifacts_workspace_session",
        ),
        Index("ix_research_artifacts_workspace_created", "workspace_id", "created_at"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    conversation_session_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    artifact_type: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    content_json: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict
    )

    conversation_session: Mapped[ConversationSession | None] = relationship(
        back_populates="artifacts", foreign_keys=[conversation_session_id]
    )
