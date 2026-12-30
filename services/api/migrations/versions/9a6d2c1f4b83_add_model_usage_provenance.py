"""Persist pricing provenance, latency, and correlation on model usage.

Revision ID: 9a6d2c1f4b83
Revises: 72d9c118b4a1
Create Date: 2026-12-30 20:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9a6d2c1f4b83"
down_revision: str | Sequence[str] | None = "72d9c118b4a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "model_usage",
        sa.Column("conversation_session_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column("model_usage", sa.Column("cost_currency", sa.String(length=3), nullable=True))
    op.add_column("model_usage", sa.Column("pricing_source", sa.String(length=500), nullable=True))
    op.add_column(
        "model_usage",
        sa.Column("pricing_effective_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("model_usage", sa.Column("latency_ms", sa.Numeric(12, 3), nullable=True))
    op.add_column("model_usage", sa.Column("correlation_id", sa.String(length=64), nullable=True))
    with op.batch_alter_table("model_usage") as batch:
        batch.create_check_constraint(
            "ck_model_usage_nonnegative_latency",
            "latency_ms IS NULL OR latency_ms >= 0",
        )
        batch.create_check_constraint(
            "ck_model_usage_cost_has_pricing_provenance",
            "cost IS NULL OR (cost_currency IS NOT NULL AND pricing_source IS NOT NULL "
            "AND pricing_effective_at IS NOT NULL)",
        )
        batch.create_foreign_key(
            "fk_model_usage_workspace_session",
            "conversation_sessions",
            ["workspace_id", "conversation_session_id"],
            ["workspace_id", "id"],
            ondelete="CASCADE",
        )
    op.create_index(
        "ix_model_usage_workspace_session",
        "model_usage",
        ["workspace_id", "conversation_session_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_model_usage_workspace_session", table_name="model_usage")
    with op.batch_alter_table("model_usage") as batch:
        batch.drop_constraint("fk_model_usage_workspace_session", type_="foreignkey")
        batch.drop_constraint("ck_model_usage_cost_has_pricing_provenance", type_="check")
        batch.drop_constraint("ck_model_usage_nonnegative_latency", type_="check")
    op.drop_column("model_usage", "conversation_session_id")
    op.drop_column("model_usage", "correlation_id")
    op.drop_column("model_usage", "latency_ms")
    op.drop_column("model_usage", "pricing_effective_at")
    op.drop_column("model_usage", "pricing_source")
    op.drop_column("model_usage", "cost_currency")
