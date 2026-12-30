"""Typed document upload, status, and version history responses."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from finrag_core.documents.status import DocumentStatus, ProcessingJobStatus


class DocumentRead(BaseModel):
    id: UUID
    workspace_id: UUID
    original_filename: str
    media_type: str
    status: DocumentStatus
    current_version_id: UUID | None = None
    version_number: int | None = Field(default=None, ge=1)
    checksum_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    byte_size: int | None = Field(default=None, ge=0)
    processing_job_id: UUID | None = None
    processing_job_status: ProcessingJobStatus | None = None
    failure_reason: str | None = Field(default=None, max_length=80)
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    items: list[DocumentRead]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=500)
    offset: int = Field(ge=0)


class DocumentUploadResponse(BaseModel):
    document: DocumentRead
    created: bool


class DocumentVersionRead(BaseModel):
    id: UUID
    version_number: int = Field(ge=1)
    checksum_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    byte_size: int = Field(ge=0)
    created_at: datetime


class DocumentVersionListResponse(BaseModel):
    items: list[DocumentVersionRead]


class DocumentDeletionResponse(BaseModel):
    document_id: UUID
    deleted_at: datetime
    retention_until: datetime
