"""Claim queued index and deletion jobs and invoke shared core services."""

import time

from finrag_core.documents.indexing import DocumentIndexingService
from finrag_core.documents.status import DocumentStatus, ProcessingJobStatus
from finrag_core.observability import record_document_job, tracer
from finrag_core.persistence.base import utc_now
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import Document, DocumentProcessingJob, DocumentVersion
from opentelemetry.trace import Status, StatusCode
from sqlalchemy import select


class DocumentIndexingWorker:
    def __init__(self, database: Database, service: DocumentIndexingService) -> None:
        self._database = database
        self._service = service

    async def run_once(self) -> bool:
        async with self._database.session_factory() as session:
            deleted_document_has_active_job = (
                select(DocumentProcessingJob.id)
                .join(
                    DocumentVersion,
                    (DocumentVersion.workspace_id == DocumentProcessingJob.workspace_id)
                    & (DocumentVersion.id == DocumentProcessingJob.document_version_id),
                )
                .where(
                    DocumentVersion.workspace_id == Document.workspace_id,
                    DocumentVersion.document_id == Document.id,
                    DocumentProcessingJob.status == ProcessingJobStatus.RUNNING.value,
                    DocumentProcessingJob.job_type != "document_index_delete",
                )
                .exists()
            )
            cleanup_statement = (
                select(DocumentProcessingJob.id)
                .join(
                    DocumentVersion,
                    (DocumentVersion.workspace_id == DocumentProcessingJob.workspace_id)
                    & (DocumentVersion.id == DocumentProcessingJob.document_version_id),
                )
                .join(
                    Document,
                    (Document.workspace_id == DocumentVersion.workspace_id)
                    & (Document.id == DocumentVersion.document_id),
                )
                .where(
                    DocumentProcessingJob.job_type == "document_index_delete",
                    DocumentProcessingJob.status == ProcessingJobStatus.QUEUED.value,
                    DocumentProcessingJob.available_at <= utc_now(),
                    Document.deleted_at.is_not(None),
                    ~deleted_document_has_active_job,
                )
                .order_by(DocumentProcessingJob.created_at, DocumentProcessingJob.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            job_id = await session.scalar(cleanup_statement)
            job_type = "document_index_delete"
            if job_id is None:
                indexing_statement = (
                    select(DocumentProcessingJob.id)
                    .join(
                        DocumentVersion,
                        (DocumentVersion.workspace_id == DocumentProcessingJob.workspace_id)
                        & (DocumentVersion.id == DocumentProcessingJob.document_version_id),
                    )
                    .join(
                        Document,
                        (Document.workspace_id == DocumentVersion.workspace_id)
                        & (Document.id == DocumentVersion.document_id),
                    )
                    .where(
                        DocumentProcessingJob.job_type == "document_indexing",
                        DocumentProcessingJob.status == ProcessingJobStatus.QUEUED.value,
                        DocumentProcessingJob.available_at <= utc_now(),
                        Document.status.in_(
                            {DocumentStatus.QUEUED.value, DocumentStatus.INDEXING.value}
                        ),
                        Document.deleted_at.is_(None),
                    )
                    .order_by(DocumentProcessingJob.created_at, DocumentProcessingJob.id)
                    .with_for_update(skip_locked=True)
                    .limit(1)
                )
                job_id = await session.scalar(indexing_statement)
                job_type = "document_indexing"
            if job_id is None:
                return False
            started = time.perf_counter()
            with tracer().start_as_current_span("document.indexing") as span:
                span.set_attribute("job.type", job_type)
                try:
                    await self._service.process(session, job_id)
                except Exception as error:
                    span.set_status(Status(StatusCode.ERROR))
                    span.set_attribute("error.type", type(error).__name__)
                    record_document_job(
                        job_type=job_type,
                        duration_ms=(time.perf_counter() - started) * 1000,
                        success=False,
                    )
                    raise
                record_document_job(
                    job_type=job_type,
                    duration_ms=(time.perf_counter() - started) * 1000,
                    success=True,
                )
            return True
