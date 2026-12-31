"""Add durable, workspace-scoped report generation jobs.

Revision ID: 4f2c8a9d1e30
Revises: c13a0f8e6d42
Create Date: 2027-01-02 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "4f2c8a9d1e30"
down_revision: str | Sequence[str] | None = "c13a0f8e6d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "research_reports",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("source_answer_message_id", sa.Uuid(), nullable=False),
        sa.Column(
            "source_tool_execution_ids",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("report_type", sa.String(length=40), nullable=False),
        sa.Column(
            "request_json",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("failure_code", sa.String(length=80), nullable=True),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dead_lettered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "artifact_metadata",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="ck_research_reports_status",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_research_reports_attempt_count"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversation_sessions.workspace_id", "conversation_sessions.id"],
            name="fk_research_reports_workspace_conversation",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_answer_message_id"],
            ["chat_messages.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_research_reports_workspace_created",
        "research_reports",
        ["workspace_id", "created_at"],
    )
    op.create_index(
        "ix_research_reports_status_available",
        "research_reports",
        ["status", "available_at", "created_at"],
    )
    op.create_index(
        "ix_research_reports_lease",
        "research_reports",
        ["status", "lease_expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_research_reports_lease", table_name="research_reports")
    op.drop_index("ix_research_reports_status_available", table_name="research_reports")
    op.drop_index("ix_research_reports_workspace_created", table_name="research_reports")
    op.drop_table("research_reports")
