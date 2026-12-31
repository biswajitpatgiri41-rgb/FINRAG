"""Workspace-authorized document upload, query, retry, and retention services."""

import asyncio
import hashlib
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.authentication.schemas import WorkspaceRole
from finrag_core.authentication.workspaces import (
    InsufficientWorkspaceRoleError,
    WorkspaceAuthorizationService,
)
from finrag_core.documents.errors import (
    DocumentAccessDeniedError,
    DocumentIntegrityError,
    DocumentNotFoundError,
    DuplicateDocumentError,
    IdempotencyConflictError,
    InvalidDocumentStateError,
    WorkspaceStorageQuotaExceededError,
)
from finrag_core.documents.status import DocumentStatus, ProcessingJobStatus
from finrag_core.documents.storage import (
    STORAGE_CHUNK_SIZE,
    DocumentStorage,
    make_workspace_storage_key,
)
from finrag_core.documents.validation import validate_document_file
from finrag_core.persistence.base import utc_now
from finrag_core.persistence.indexing import DocumentIndexingRepository
from finrag_core.persistence.models import (
    AuditEvent,
    Document,
    DocumentProcessingJob,
    DocumentVersion,
)
from finrag_core.persistence.repositories import DocumentRepository
from finrag_core.schemas.documents import (
    DocumentDeletionResponse,
    DocumentListResponse,
    DocumentRead,
    DocumentVersionListResponse,
    DocumentVersionRead,
)

IDEMPOTENCY_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{16,128}$")
UPLOAD_ROLES = {WorkspaceRole.OWNER, WorkspaceRole.ADMIN, WorkspaceRole.RESEARCHER}
DELETE_ROLES = {WorkspaceRole.OWNER, WorkspaceRole.ADMIN}


@dataclass(frozen=True)
class DocumentUploadResult:
    document: DocumentRead
    created: bool


@dataclass(frozen=True)
class DocumentDownload:
    filename: str
    media_type: str
    byte_size: int
    chunks: AsyncIterator[bytes]


async def _prepend_chunk(first: bytes, chunks: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    yield first
    async for chunk in chunks:
        yield chunk


class DocumentService:
    def __init__(
        self,
        storage: DocumentStorage,
        *,
        max_file_size_bytes: int,
        workspace_quota_bytes: int,
        retention_days: int,
        repository: DocumentRepository | None = None,
        indexing_repository: DocumentIndexingRepository | None = None,
        authorization: WorkspaceAuthorizationService | None = None,
    ) -> None:
        if max_file_size_bytes < 1:
            raise ValueError("max_file_size_bytes must be positive")
        if workspace_quota_bytes < 1:
            raise ValueError("workspace_quota_bytes must be positive")
        if retention_days < 1:
            raise ValueError("retention_days must be positive")
        self.storage = storage
        self.max_file_size_bytes = max_file_size_bytes
        self.workspace_quota_bytes = workspace_quota_bytes
        self.retention_days = retention_days
        self.repository = repository or DocumentRepository()
        self.indexing_repository = indexing_repository or DocumentIndexingRepository()
        self.authorization = authorization or WorkspaceAuthorizationService()

    @staticmethod
    def _document_read(
        document: Document,
        *,
        version: DocumentVersion | None = None,
        job: DocumentProcessingJob | None = None,
    ) -> DocumentRead:
        if version is None and document.versions:
            version = max(document.versions, key=lambda item: item.version_number)
        if job is None and version is not None and version.processing_jobs:
            job = max(version.processing_jobs, key=lambda item: item.created_at)
        return DocumentRead(
            id=document.id,
            workspace_id=document.workspace_id,
            original_filename=document.original_filename,
            media_type=document.media_type,
            status=DocumentStatus(document.status.upper()),
            current_version_id=version.id if version is not None else None,
            version_number=version.version_number if version is not None else None,
            checksum_sha256=version.content_hash if version is not None else None,
            byte_size=version.byte_size if version is not None else None,
            processing_job_id=job.id if job is not None else None,
            processing_job_status=ProcessingJobStatus(job.status) if job is not None else None,
            failure_reason=job.error_code if job is not None else None,
            created_at=document.created_at,
            updated_at=document.updated_at,
        )

    async def _authorize(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        workspace_id: UUID,
        roles: set[WorkspaceRole] | None = None,
    ) -> None:
        try:
            await self.authorization.authorize(
                session,
                user_id=user_id,
                workspace_id=workspace_id,
                allowed_roles=roles,
            )
        except InsufficientWorkspaceRoleError as exc:
            raise DocumentAccessDeniedError("Workspace access denied") from exc

    @staticmethod
    def _idempotency_hash(key: str | None) -> str | None:
        if key is None:
            return None
        if IDEMPOTENCY_KEY_PATTERN.fullmatch(key) is None:
            raise ValueError("Idempotency-Key must contain 16-128 safe characters")
        return hashlib.sha256(key.encode("utf-8")).hexdigest()

    @staticmethod
    async def _source_chunks(source: BinaryIO) -> AsyncIterator[bytes]:
        await asyncio.to_thread(source.seek, 0)
        while chunk := await asyncio.to_thread(source.read, STORAGE_CHUNK_SIZE):
            yield chunk

    async def upload(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        user_id: UUID,
        source: BinaryIO,
        filename: str,
        declared_media_type: str | None,
        idempotency_key: str | None = None,
    ) -> DocumentUploadResult:
        await self._authorize(
            session,
            user_id=user_id,
            workspace_id=workspace_id,
            roles=UPLOAD_ROLES,
        )
        key_hash = self._idempotency_hash(idempotency_key)
        validated = await asyncio.to_thread(
            validate_document_file,
            source,
            filename=filename,
            declared_media_type=declared_media_type,
            max_file_size=self.max_file_size_bytes,
        )

        if await self.repository.lock_accessible_workspace(session, workspace_id, user_id) is None:
            raise DocumentAccessDeniedError("Workspace access denied")

        if key_hash is not None:
            existing = await self.repository.get_by_idempotency_key(session, workspace_id, key_hash)
            if existing is not None:
                document, version = existing
                if (
                    document.deleted_at is not None
                    or version.content_hash != validated.checksum_sha256
                ):
                    raise IdempotencyConflictError(
                        "Idempotency-Key was already used for a different upload"
                    )
                return DocumentUploadResult(
                    document=self._document_read(document, version=version),
                    created=False,
                )

        duplicate = await self.repository.get_by_checksum(
            session, workspace_id, validated.checksum_sha256
        )
        if duplicate is not None:
            raise DuplicateDocumentError("This document already exists in the workspace")

        current_usage = await self.repository.storage_usage(session, workspace_id)
        if current_usage + validated.byte_size > self.workspace_quota_bytes:
            raise WorkspaceStorageQuotaExceededError("Workspace storage quota exceeded")

        document_id = uuid4()
        version_id = uuid4()
        job_id = uuid4()
        storage_key = make_workspace_storage_key(workspace_id, version_id)
        stored_object_written = False
        database_committed = False
        try:
            stored = await self.storage.put(storage_key, self._source_chunks(source))
            stored_object_written = True
            if (
                stored.byte_size != validated.byte_size
                or stored.checksum_sha256 != validated.checksum_sha256
            ):
                raise DocumentIntegrityError("Stored document checksum verification failed")

            job = DocumentProcessingJob(
                id=job_id,
                workspace_id=workspace_id,
                job_type="document_ingestion",
                status=ProcessingJobStatus.QUEUED.value,
                attempt_count=0,
                error_code=None,
            )
            version = DocumentVersion(
                id=version_id,
                workspace_id=workspace_id,
                document_id=document_id,
                version_number=1,
                content_hash=validated.checksum_sha256,
                byte_size=validated.byte_size,
                idempotency_key_hash=key_hash,
                processing_jobs=[job],
            )
            document = Document(
                id=document_id,
                workspace_id=workspace_id,
                uploaded_by_user_id=user_id,
                original_filename=validated.filename,
                storage_key=storage_key,
                media_type=validated.media_type,
                status=DocumentStatus.QUEUED.value,
                metadata_json={"format": validated.format.value},
                versions=[version],
            )
            session.add(document)
            session.add(
                AuditEvent(
                    workspace_id=workspace_id,
                    actor_user_id=user_id,
                    action="document.uploaded",
                    resource_type="document",
                    resource_id=str(document_id),
                    details_json={
                        "version_id": str(version_id),
                        "byte_size": validated.byte_size,
                        "media_type": validated.media_type,
                    },
                )
            )
            await session.flush()
            await session.commit()
            database_committed = True
            return DocumentUploadResult(
                document=self._document_read(document, version=version, job=job),
                created=True,
            )
        except IntegrityError:
            await session.rollback()
            if key_hash is not None:
                concurrent_idempotent_upload = await self.repository.get_by_idempotency_key(
                    session, workspace_id, key_hash
                )
                if concurrent_idempotent_upload is not None:
                    existing_document, existing_version = concurrent_idempotent_upload
                    if (
                        existing_document.deleted_at is None
                        and existing_version.content_hash == validated.checksum_sha256
                    ):
                        return DocumentUploadResult(
                            document=self._document_read(
                                existing_document, version=existing_version
                            ),
                            created=False,
                        )
                    raise IdempotencyConflictError(
                        "Idempotency-Key was already used for a different upload"
                    )
            concurrent_duplicate = await self.repository.get_by_checksum(
                session, workspace_id, validated.checksum_sha256
            )
            if concurrent_duplicate is not None:
                raise DuplicateDocumentError("This document already exists in the workspace")
            raise
        finally:
            if stored_object_written and not database_committed:
                await self.storage.delete(storage_key)

    async def list_documents(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        user_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> DocumentListResponse:
        await self._authorize(session, user_id=user_id, workspace_id=workspace_id)
        documents = await self.repository.list_for_workspace(
            session,
            workspace_id,
            user_id,
            limit=limit,
            offset=offset,
        )
        total = await self.repository.count_for_workspace(session, workspace_id, user_id)
        return DocumentListResponse(
            items=[self._document_read(document) for document in documents],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_document(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        user_id: UUID,
        document_id: UUID,
    ) -> DocumentRead:
        await self._authorize(session, user_id=user_id, workspace_id=workspace_id)
        document = await self.repository.get(session, workspace_id, user_id, document_id)
        if document is None:
            raise DocumentNotFoundError("Document not found")
        return self._document_read(document)

    async def download(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        user_id: UUID,
        document_id: UUID,
    ) -> DocumentDownload:
        await self._authorize(session, user_id=user_id, workspace_id=workspace_id)
        document = await self.repository.get(session, workspace_id, user_id, document_id)
        if document is None:
            raise DocumentNotFoundError("Document not found")
        versions = await self.repository.list_versions(session, workspace_id, document_id)
        if not versions:
            raise DocumentIntegrityError("Document has no stored version")
        version = max(versions, key=lambda item: item.version_number)
        chunks = self.storage.read_chunks(document.storage_key)
        try:
            first_chunk = await anext(chunks)
        except StopAsyncIteration:
            first_chunk = b""
        return DocumentDownload(
            filename=document.original_filename,
            media_type=document.media_type,
            byte_size=version.byte_size,
            chunks=_prepend_chunk(first_chunk, chunks) if first_chunk else chunks,
        )

    async def list_versions(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        user_id: UUID,
        document_id: UUID,
    ) -> DocumentVersionListResponse:
        await self._authorize(session, user_id=user_id, workspace_id=workspace_id)
        document = await self.repository.get(session, workspace_id, user_id, document_id)
        if document is None:
            raise DocumentNotFoundError("Document not found")
        versions = await self.repository.list_versions(session, workspace_id, document_id)
        return DocumentVersionListResponse(
            items=[
                DocumentVersionRead(
                    id=version.id,
                    version_number=version.version_number,
                    checksum_sha256=version.content_hash,
                    byte_size=version.byte_size,
                    created_at=version.created_at,
                )
                for version in versions
            ]
        )

    async def delete(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        user_id: UUID,
        document_id: UUID,
    ) -> DocumentDeletionResponse:
        await self._authorize(
            session,
            user_id=user_id,
            workspace_id=workspace_id,
            roles=DELETE_ROLES,
        )
        document = await self.repository.get(session, workspace_id, user_id, document_id)
        if document is None:
            raise DocumentNotFoundError("Document not found")
        for version in document.versions:
            indexing_job_exists = False
            for job in version.processing_jobs:
                if job.job_type == "document_indexing":
                    indexing_job_exists = True
                if (
                    job.job_type in {"document_ingestion", "document_indexing"}
                    and job.status == ProcessingJobStatus.QUEUED.value
                ):
                    job.status = ProcessingJobStatus.CANCELLED.value
            has_chunks = await self.indexing_repository.has_version_chunks(
                session,
                workspace_id=workspace_id,
                document_version_id=version.id,
            )
            if has_chunks or indexing_job_exists:
                session.add(
                    DocumentProcessingJob(
                        workspace_id=workspace_id,
                        document_version_id=version.id,
                        job_type="document_index_delete",
                        status=ProcessingJobStatus.QUEUED.value,
                        attempt_count=0,
                    )
                )
        deleted_at = utc_now()
        document.deleted_at = deleted_at
        session.add(
            AuditEvent(
                workspace_id=workspace_id,
                actor_user_id=user_id,
                action="document.deleted",
                resource_type="document",
                resource_id=str(document_id),
                details_json={
                    "retention_days": self.retention_days,
                    "retention_until": (
                        deleted_at + timedelta(days=self.retention_days)
                    ).isoformat(),
                },
            )
        )
        await session.commit()
        return DocumentDeletionResponse(
            document_id=document_id,
            deleted_at=deleted_at,
            retention_until=deleted_at + timedelta(days=self.retention_days),
        )

    async def retry(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        user_id: UUID,
        document_id: UUID,
    ) -> DocumentRead:
        await self._authorize(
            session,
            user_id=user_id,
            workspace_id=workspace_id,
            roles=UPLOAD_ROLES,
        )
        document = await self.repository.get(session, workspace_id, user_id, document_id)
        if document is None:
            raise DocumentNotFoundError("Document not found")
        if document.status == DocumentStatus.QUEUED.value:
            return self._document_read(document)
        if document.status != DocumentStatus.FAILED.value:
            raise InvalidDocumentStateError("Only failed documents can be retried")
        if not document.versions:
            raise DocumentIntegrityError("Failed document has no uploaded version")
        latest_version = max(document.versions, key=lambda item: item.version_number)
        if not latest_version.processing_jobs:
            raise InvalidDocumentStateError("Failed document has no retryable processing job")
        latest_job = max(latest_version.processing_jobs, key=lambda item: item.created_at)
        if latest_job.status != ProcessingJobStatus.FAILED.value:
            raise InvalidDocumentStateError("Failed document has no retryable processing job")

        latest_job.status = ProcessingJobStatus.QUEUED.value
        latest_job.error_code = None
        latest_job.attempt_count = 0
        latest_job.available_at = utc_now()
        latest_job.dead_lettered_at = None
        document.status = DocumentStatus.QUEUED.value
        session.add(
            AuditEvent(
                workspace_id=workspace_id,
                actor_user_id=user_id,
                action="document.processing_retried",
                resource_type="document",
                resource_id=str(document_id),
                details_json={"job_id": str(latest_job.id)},
            )
        )
        await session.commit()
        return self._document_read(document, version=latest_version, job=latest_job)

    async def purge_expired_documents(
        self,
        session: AsyncSession,
        *,
        now: datetime | None = None,
        limit: int = 100,
    ) -> int:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        current_time = now or utc_now()
        cutoff = current_time - timedelta(days=self.retention_days)
        documents = await self.repository.list_expired_deleted(
            session,
            cutoff=cutoff,
            limit=limit,
        )
        removed = 0
        for document in documents:
            jobs = [job for version in document.versions for job in version.processing_jobs]
            if any(
                job.status == ProcessingJobStatus.RUNNING.value
                or (
                    job.job_type == "document_index_delete"
                    and job.status != ProcessingJobStatus.SUCCEEDED.value
                )
                for job in jobs
            ):
                continue
            storage_keys = {document.storage_key}
            for version in document.versions:
                storage_keys.add(make_workspace_storage_key(document.workspace_id, version.id))
                storage_keys.add(version.id.hex)
            for storage_key in storage_keys:
                await self.storage.delete(storage_key)
            await session.delete(document)
            removed += 1
        await session.commit()
        return removed
