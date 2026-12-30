from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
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
        CheckConstraint("input_tokens >= 0", name="ck_model_usage_nonnegative_input_tokens"),
        CheckConstraint("output_tokens >= 0", name="ck_model_usage_nonnegative_output_tokens"),
        CheckConstraint("cost IS NULL OR cost >= 0", name="ck_model_usage_nonnegative_cost"),
        Index("ix_model_usage_workspace_created", "workspace_id", "created_at"),
        Index("ix_model_usage_workspace_provider", "workspace_id", "provider_name"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    provider_name: Mapped[str] = mapped_column(String(100), nullable=False)
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(200), nullable=True)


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
