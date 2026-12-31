"""Persistent document-processing job state transitions for trusted workers."""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.documents.errors import (
    DocumentIntegrityError,
    DocumentNotFoundError,
    InvalidDocumentStateError,
)
from finrag_core.documents.status import (
    DocumentStatus,
    ProcessingFailureCode,
    ProcessingJobStatus,
)
from finrag_core.persistence.base import utc_now
from finrag_core.persistence.models import Document, DocumentProcessingJob, DocumentVersion

MAX_PROCESSING_ATTEMPTS = 5
MAX_RETRY_DELAY_SECONDS = 300


class DocumentJobLifecycle:
    async def _load_locked(
        self,
        session: AsyncSession,
        job_id: UUID,
        *,
        allow_deleted: bool = False,
    ) -> tuple[DocumentProcessingJob, DocumentVersion, Document]:
        job = await session.scalar(
            select(DocumentProcessingJob)
            .where(DocumentProcessingJob.id == job_id)
            .with_for_update()
        )
        if job is None:
            raise DocumentNotFoundError("Processing job not found")
        version = await session.scalar(
            select(DocumentVersion)
            .where(
                DocumentVersion.workspace_id == job.workspace_id,
                DocumentVersion.id == job.document_version_id,
            )
            .with_for_update()
        )
        if version is None:
            raise DocumentIntegrityError("Processing job has no document version")
        document = await session.scalar(
            select(Document)
            .where(
                Document.workspace_id == job.workspace_id,
                Document.id == version.document_id,
            )
            .with_for_update()
        )
        if document is None:
            raise DocumentIntegrityError("Processing job has no document")
        if document.deleted_at is not None and not allow_deleted:
            raise InvalidDocumentStateError("Deleted documents cannot be processed")
        return job, version, document

    async def start(self, session: AsyncSession, job_id: UUID) -> None:
        job, _, document = await self._load_locked(session, job_id)
        if (
            job.status != ProcessingJobStatus.QUEUED.value
            or document.status != DocumentStatus.QUEUED.value
        ):
            raise InvalidDocumentStateError("Processing job is not queued")
        job.status = ProcessingJobStatus.RUNNING.value
        job.attempt_count += 1
        job.dead_lettered_at = None
        document.status = DocumentStatus.PROCESSING.value
        await session.commit()

    async def mark_indexing(self, session: AsyncSession, job_id: UUID) -> None:
        job, _, document = await self._load_locked(session, job_id, allow_deleted=True)
        if (
            job.status != ProcessingJobStatus.RUNNING.value
            or document.status != DocumentStatus.PROCESSING.value
        ):
            raise InvalidDocumentStateError("Document is not in the processing state")
        document.status = DocumentStatus.INDEXING.value
        await session.commit()

    async def start_indexing(self, session: AsyncSession, job_id: UUID) -> None:
        job, _, document = await self._load_locked(session, job_id)
        if (
            job.job_type != "document_indexing"
            or job.status != ProcessingJobStatus.QUEUED.value
            or document.status not in {DocumentStatus.QUEUED.value, DocumentStatus.INDEXING.value}
        ):
            raise InvalidDocumentStateError("Document indexing job is not queued")
        job.status = ProcessingJobStatus.RUNNING.value
        job.attempt_count += 1
        job.error_code = None
        job.dead_lettered_at = None
        document.status = DocumentStatus.INDEXING.value
        await session.commit()

    async def mark_ready(self, session: AsyncSession, job_id: UUID) -> None:
        job, _, document = await self._load_locked(session, job_id, allow_deleted=True)
        if (
            job.status != ProcessingJobStatus.RUNNING.value
            or document.status != DocumentStatus.INDEXING.value
        ):
            raise InvalidDocumentStateError("Document is not in the indexing state")
        job.status = ProcessingJobStatus.SUCCEEDED.value
        job.error_code = None
        document.status = DocumentStatus.READY.value
        await session.commit()

    async def mark_extraction_complete(self, session: AsyncSession, job_id: UUID) -> None:
        job, version, document = await self._load_locked(session, job_id, allow_deleted=True)
        if (
            job.status != ProcessingJobStatus.RUNNING.value
            or document.status != DocumentStatus.INDEXING.value
        ):
            raise InvalidDocumentStateError("Document extraction is not in the indexing state")
        if document.deleted_at is not None:
            job.status = ProcessingJobStatus.CANCELLED.value
            await session.commit()
            return
        job.status = ProcessingJobStatus.SUCCEEDED.value
        job.error_code = None
        session.add(
            DocumentProcessingJob(
                workspace_id=job.workspace_id,
                document_version_id=version.id,
                job_type="document_indexing",
                status=ProcessingJobStatus.QUEUED.value,
                attempt_count=0,
            )
        )
        await session.commit()

    async def mark_failed(
        self,
        session: AsyncSession,
        job_id: UUID,
        failure: ProcessingFailureCode,
        *,
        retryable: bool = False,
    ) -> None:
        job, _, document = await self._load_locked(session, job_id, allow_deleted=True)
        if job.status != ProcessingJobStatus.RUNNING.value or document.status not in {
            DocumentStatus.PROCESSING.value,
            DocumentStatus.INDEXING.value,
        }:
            raise InvalidDocumentStateError("Only active processing jobs can fail")
        now = utc_now()
        job.error_code = failure.value
        if retryable and job.attempt_count < MAX_PROCESSING_ATTEMPTS:
            delay_seconds = min(
                2 ** max(job.attempt_count - 1, 0),
                MAX_RETRY_DELAY_SECONDS,
            )
            job.status = ProcessingJobStatus.QUEUED.value
            job.available_at = now + timedelta(seconds=delay_seconds)
            job.dead_lettered_at = None
            document.status = DocumentStatus.QUEUED.value
        else:
            job.status = ProcessingJobStatus.FAILED.value
            job.dead_lettered_at = now if job.attempt_count >= MAX_PROCESSING_ATTEMPTS else None
            document.status = DocumentStatus.FAILED.value
        await session.commit()
