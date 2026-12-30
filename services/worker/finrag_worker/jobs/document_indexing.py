"""Claim queued index and deletion jobs and invoke shared core services."""

from finrag_core.documents.indexing import DocumentIndexingService
from finrag_core.documents.status import DocumentStatus, ProcessingJobStatus
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import Document, DocumentProcessingJob, DocumentVersion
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
                    Document.deleted_at.is_not(None),
                    ~deleted_document_has_active_job,
                )
                .order_by(DocumentProcessingJob.created_at, DocumentProcessingJob.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            job_id = await session.scalar(cleanup_statement)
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
            if job_id is None:
                return False
            await self._service.process(session, job_id)
            return True
