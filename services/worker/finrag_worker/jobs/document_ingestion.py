"""Claim queued document jobs and run the shared core extraction service."""

import time

from finrag_core.documents.ingestion import DocumentIngestionService
from finrag_core.documents.status import DocumentStatus, ProcessingJobStatus
from finrag_core.observability import record_document_job, tracer
from finrag_core.persistence.base import utc_now
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import (
    Document,
    DocumentProcessingJob,
    DocumentVersion,
)
from opentelemetry.trace import Status, StatusCode
from sqlalchemy import select


class DocumentIngestionWorker:
    def __init__(self, database: Database, service: DocumentIngestionService) -> None:
        self._database = database
        self._service = service

    async def run_once(self) -> bool:
        async with self._database.session_factory() as session:
            statement = (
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
                    DocumentProcessingJob.job_type == "document_ingestion",
                    DocumentProcessingJob.status == ProcessingJobStatus.QUEUED.value,
                    DocumentProcessingJob.available_at <= utc_now(),
                    Document.status == DocumentStatus.QUEUED.value,
                    Document.deleted_at.is_(None),
                )
                .order_by(DocumentProcessingJob.created_at, DocumentProcessingJob.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            job_id = await session.scalar(statement)
            if job_id is None:
                return False
            started = time.perf_counter()
            with tracer().start_as_current_span("document.ingestion") as span:
                span.set_attribute("job.type", "document_ingestion")
                try:
                    await self._service.process(session, job_id)
                except Exception as error:
                    span.set_status(Status(StatusCode.ERROR))
                    span.set_attribute("error.type", type(error).__name__)
                    record_document_job(
                        job_type="document_ingestion",
                        duration_ms=(time.perf_counter() - started) * 1000,
                        success=False,
                    )
                    raise
                record_document_job(
                    job_type="document_ingestion",
                    duration_ms=(time.perf_counter() - started) * 1000,
                    success=True,
                )
            return True
