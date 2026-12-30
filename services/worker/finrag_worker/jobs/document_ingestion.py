"""Claim queued PDF jobs and run the shared core extraction service."""

from finrag_core.documents.ingestion import DocumentIngestionService
from finrag_core.documents.status import DocumentStatus, ProcessingJobStatus
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import (
    Document,
    DocumentProcessingJob,
    DocumentVersion,
)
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
                    Document.status == DocumentStatus.QUEUED.value,
                    Document.media_type == "application/pdf",
                    Document.deleted_at.is_(None),
                )
                .order_by(DocumentProcessingJob.created_at, DocumentProcessingJob.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            job_id = await session.scalar(statement)
            if job_id is None:
                return False
            await self._service.process(session, job_id)
            return True
