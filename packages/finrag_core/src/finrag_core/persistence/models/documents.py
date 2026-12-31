from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from finrag_core.documents.status import DocumentStatus

from .base import Base, JSONDocument, SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin, utc_now
from .identity import User


class Document(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_documents_workspace_id"),
        UniqueConstraint("workspace_id", "storage_key", name="uq_documents_workspace_storage"),
        CheckConstraint(
            "status IN ('UPLOADED', 'VALIDATING', 'QUEUED', 'PROCESSING', 'INDEXING', 'READY', 'FAILED')",
            name="ck_documents_status",
        ),
        Index("ix_documents_workspace_status", "workspace_id", "status"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    uploaded_by_user_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    original_filename: Mapped[str] = mapped_column(String(500), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    media_type: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=DocumentStatus.UPLOADED.value
    )
    metadata_json: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict
    )

    versions: Mapped[list["DocumentVersion"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DocumentVersion.version_number",
    )
    uploaded_by: Mapped[User | None] = relationship(foreign_keys=[uploaded_by_user_id])


class DocumentVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            ondelete="CASCADE",
            name="fk_document_versions_workspace_document",
        ),
        UniqueConstraint("document_id", "version_number", name="uq_document_versions_number"),
        UniqueConstraint("workspace_id", "id", name="uq_document_versions_workspace_id"),
        Index(
            "uq_document_versions_workspace_idempotency",
            "workspace_id",
            "idempotency_key_hash",
            unique=True,
        ),
        Index("ix_document_versions_workspace_checksum", "workspace_id", "content_hash"),
        CheckConstraint("version_number >= 1", name="ck_document_versions_positive_version"),
        CheckConstraint("byte_size >= 0", name="ck_document_versions_nonnegative_size"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    document: Mapped[Document] = relationship(back_populates="versions", foreign_keys=[document_id])
    pages: Mapped[list["DocumentPage"]] = relationship(
        back_populates="document_version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DocumentPage.page_number",
    )
    tables: Mapped[list["DocumentTable"]] = relationship(
        back_populates="document_version", cascade="all, delete-orphan", passive_deletes=True
    )
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document_version", cascade="all, delete-orphan", passive_deletes=True
    )
    processing_jobs: Mapped[list["DocumentProcessingJob"]] = relationship(
        back_populates="document_version",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class DocumentPage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "document_pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            ondelete="CASCADE",
            name="fk_document_pages_workspace_version",
        ),
        UniqueConstraint("document_version_id", "page_number", name="uq_document_pages_number"),
        UniqueConstraint("workspace_id", "id", name="uq_document_pages_workspace_id"),
        CheckConstraint("page_number >= 1", name="ck_document_pages_positive_number"),
        Index("ix_document_pages_workspace_version", "workspace_id", "document_version_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    extraction_status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    metadata_json: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict
    )

    document_version: Mapped[DocumentVersion] = relationship(
        back_populates="pages", foreign_keys=[document_version_id]
    )
    tables: Mapped[list["DocumentTable"]] = relationship(
        back_populates="page",
        cascade="all, delete-orphan",
        passive_deletes=True,
        overlaps="tables",
    )
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="page", passive_deletes=True, overlaps="chunks"
    )


class DocumentTable(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "document_tables"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            ondelete="CASCADE",
            name="fk_document_tables_workspace_version",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "page_id"],
            ["document_pages.workspace_id", "document_pages.id"],
            ondelete="CASCADE",
            name="fk_document_tables_workspace_page",
        ),
        UniqueConstraint("document_version_id", "table_number", name="uq_document_tables_number"),
        UniqueConstraint("workspace_id", "id", name="uq_document_tables_workspace_id"),
        CheckConstraint("table_number >= 1", name="ck_document_tables_positive_number"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    page_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    table_number: Mapped[int] = mapped_column(Integer, nullable=False)
    caption: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cells_json: Mapped[list[list[object]]] = mapped_column(
        JSONDocument, nullable=False, default=list
    )
    metadata_json: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict, server_default=text("'{}'")
    )

    document_version: Mapped[DocumentVersion] = relationship(
        back_populates="tables", foreign_keys=[document_version_id]
    )
    page: Mapped[DocumentPage] = relationship(back_populates="tables", foreign_keys=[page_id])
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="source_table", passive_deletes=True, overlaps="chunks"
    )


class DocumentChunk(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            ondelete="CASCADE",
            name="fk_document_chunks_workspace_version",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "page_id"],
            ["document_pages.workspace_id", "document_pages.id"],
            ondelete="CASCADE",
            name="fk_document_chunks_workspace_page",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "source_table_id"],
            ["document_tables.workspace_id", "document_tables.id"],
            ondelete="CASCADE",
            name="fk_document_chunks_workspace_table",
        ),
        UniqueConstraint("document_version_id", "chunk_index", name="uq_document_chunks_index"),
        UniqueConstraint("workspace_id", "id", name="uq_document_chunks_workspace_id"),
        CheckConstraint("chunk_index >= 0", name="ck_document_chunks_nonnegative_index"),
        CheckConstraint(
            "token_count IS NULL OR token_count >= 0",
            name="ck_document_chunks_nonnegative_tokens",
        ),
        Index("ix_document_chunks_workspace_version", "workspace_id", "document_version_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    page_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    source_table_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column(
        JSONDocument, nullable=False, default=dict
    )

    document_version: Mapped[DocumentVersion] = relationship(
        back_populates="chunks", foreign_keys=[document_version_id]
    )
    page: Mapped[DocumentPage | None] = relationship(
        back_populates="chunks", foreign_keys=[page_id]
    )
    source_table: Mapped[DocumentTable | None] = relationship(
        back_populates="chunks", foreign_keys=[source_table_id]
    )


class DocumentProcessingJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "document_processing_jobs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "document_version_id"],
            ["document_versions.workspace_id", "document_versions.id"],
            ondelete="CASCADE",
            name="fk_document_jobs_workspace_version",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_document_processing_jobs_status",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_document_jobs_nonnegative_attempts"),
        Index("ix_document_jobs_workspace_status", "workspace_id", "status"),
        Index("ix_document_jobs_status_available", "status", "available_at", "created_at"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    document_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    job_type: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    dead_lettered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    document_version: Mapped[DocumentVersion] = relationship(
        back_populates="processing_jobs", foreign_keys=[document_version_id]
    )
