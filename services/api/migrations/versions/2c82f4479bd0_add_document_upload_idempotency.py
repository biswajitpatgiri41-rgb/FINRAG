"""Add document upload idempotency and state constraints.

Revision ID: 2c82f4479bd0
Revises: cd4b6ca8f376
Create Date: 2026-12-30 18:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2c82f4479bd0"
down_revision: str | Sequence[str] | None = "cd4b6ca8f376"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DOCUMENT_STATUSES = (
    "'UPLOADED', 'VALIDATING', 'QUEUED', 'PROCESSING', 'INDEXING', 'READY', 'FAILED'"
)


def upgrade() -> None:
    op.execute("UPDATE documents SET status = UPPER(status)")
    with op.batch_alter_table("documents") as batch:
        batch.create_check_constraint(
            "ck_documents_status",
            f"status IN ({DOCUMENT_STATUSES})",
        )

    op.add_column(
        "document_versions",
        sa.Column("idempotency_key_hash", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "uq_document_versions_workspace_idempotency",
        "document_versions",
        ["workspace_id", "idempotency_key_hash"],
        unique=True,
    )
    op.create_index(
        "ix_document_versions_workspace_checksum",
        "document_versions",
        ["workspace_id", "content_hash"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_document_versions_workspace_checksum",
        table_name="document_versions",
    )
    op.drop_index(
        "uq_document_versions_workspace_idempotency",
        table_name="document_versions",
    )
    op.drop_column("document_versions", "idempotency_key_hash")
    with op.batch_alter_table("documents") as batch:
        batch.drop_constraint("ck_documents_status", type_="check")
    op.execute("UPDATE documents SET status = LOWER(status)")
