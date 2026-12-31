"""Add bounded document processing retry scheduling.

Revision ID: c13a0f8e6d42
Revises: 9a6d2c1f4b83
Create Date: 2026-12-31 13:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c13a0f8e6d42"
down_revision: str | Sequence[str] | None = "9a6d2c1f4b83"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "document_processing_jobs",
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.add_column(
        "document_processing_jobs",
        sa.Column("dead_lettered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_document_jobs_status_available",
        "document_processing_jobs",
        ["status", "available_at", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_document_jobs_status_available",
        table_name="document_processing_jobs",
    )
    op.drop_column("document_processing_jobs", "dead_lettered_at")
    op.drop_column("document_processing_jobs", "available_at")
