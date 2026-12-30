"""Add structured provenance metadata to extracted document tables.

Revision ID: 72d9c118b4a1
Revises: 2c82f4479bd0
Create Date: 2027-01-03 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "72d9c118b4a1"
down_revision: str | Sequence[str] | None = "2c82f4479bd0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "document_tables",
        sa.Column(
            "metadata_json",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("document_tables", "metadata_json")
