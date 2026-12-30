from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, JSONDocument, TimestampMixin, UUIDPrimaryKeyMixin


class AuditEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_workspace_created", "workspace_id", "created_at"),
        Index("ix_audit_events_workspace_resource", "workspace_id", "resource_type", "resource_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    actor_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    details_json: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict
    )


class ModelUsage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "model_usage"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_session_id"],
            ["conversation_sessions.workspace_id", "conversation_sessions.id"],
            ondelete="CASCADE",
            name="fk_model_usage_workspace_session",
        ),
        CheckConstraint("input_tokens >= 0", name="ck_model_usage_nonnegative_input_tokens"),
        CheckConstraint("output_tokens >= 0", name="ck_model_usage_nonnegative_output_tokens"),
        CheckConstraint("cost IS NULL OR cost >= 0", name="ck_model_usage_nonnegative_cost"),
        CheckConstraint(
            "latency_ms IS NULL OR latency_ms >= 0", name="ck_model_usage_nonnegative_latency"
        ),
        CheckConstraint(
            "cost IS NULL OR (cost_currency IS NOT NULL AND pricing_source IS NOT NULL "
            "AND pricing_effective_at IS NOT NULL)",
            name="ck_model_usage_cost_has_pricing_provenance",
        ),
        Index("ix_model_usage_workspace_created", "workspace_id", "created_at"),
        Index("ix_model_usage_workspace_provider", "workspace_id", "provider_name"),
        Index("ix_model_usage_workspace_session", "workspace_id", "conversation_session_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    conversation_session_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    provider_name: Mapped[str] = mapped_column(String(100), nullable=False)
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    cost_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    pricing_source: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pricing_effective_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    latency_ms: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class EvaluationRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "evaluation_runs"
    __table_args__ = (
        Index("ix_evaluation_runs_workspace_created", "workspace_id", "created_at"),
        Index("ix_evaluation_runs_workspace_status", "workspace_id", "status"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    dataset_name: Mapped[str] = mapped_column(String(300), nullable=False)
    metrics_json: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict
    )
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
