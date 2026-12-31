"""Shared, idempotent document indexing and index cleanup services."""

import asyncio
from datetime import timedelta
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.documents.jobs import MAX_RETRY_DELAY_SECONDS, DocumentJobLifecycle
from finrag_core.documents.status import (
    DocumentStatus,
    ProcessingFailureCode,
    ProcessingJobStatus,
)
from finrag_core.embeddings.service import EmbeddingBatchService, EmbeddingSpace
from finrag_core.ingestion.chunker import IndexedChunk, StructureAwareChunker
from finrag_core.persistence.base import utc_now
from finrag_core.persistence.indexing import DocumentIndexingRepository
from finrag_core.persistence.models import (
    Document,
    DocumentProcessingJob,
    DocumentVersion,
)
from finrag_core.providers.errors import (
    ProviderAuthenticationError,
    ProviderBadRequestError,
    ProviderConfigurationError,
    ProviderError,
    ProviderNotFoundError,
)
from finrag_core.retrieval.vector_search import VectorIndex, VectorIndexError, VectorPoint

MAX_INDEX_DELETE_ATTEMPTS = 5


class DocumentIndexingFailure(RuntimeError):
    def __init__(
        self,
        message: str,
        failure_code: ProcessingFailureCode = ProcessingFailureCode.PROCESSING_FAILED,
    ) -> None:
        super().__init__(message)
        self.failure_code = failure_code


class DocumentIndexingService:
    def __init__(
        self,
        embeddings: EmbeddingBatchService,
        vector_index: VectorIndex,
        *,
        repository: DocumentIndexingRepository | None = None,
        lifecycle: DocumentJobLifecycle | None = None,
        chunker: StructureAwareChunker | None = None,
        vector_batch_size: int = 64,
    ) -> None:
        if not 1 <= vector_batch_size <= 2048:
            raise ValueError("vector_batch_size must be between 1 and 2048")
        self._embeddings = embeddings
        self._vector_index = vector_index
        self._repository = repository or DocumentIndexingRepository()
        self._lifecycle = lifecycle or DocumentJobLifecycle()
        self._chunker = chunker or StructureAwareChunker()
        self._vector_batch_size = vector_batch_size

    async def enqueue_reindex(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        document_id: UUID,
        document_version_id: UUID,
    ) -> UUID:
        target = await self._repository.lock_reindex_target(
            session,
            workspace_id=workspace_id,
            document_id=document_id,
            document_version_id=document_version_id,
        )
        if target is None:
            await session.rollback()
            raise DocumentIndexingFailure("Document version is not available in this workspace")
        document, version = target
        if version.parser_name is None or document.status not in {
            DocumentStatus.READY.value,
            DocumentStatus.FAILED.value,
            DocumentStatus.INDEXING.value,
        }:
            await session.rollback()
            raise DocumentIndexingFailure("Document version has no completed extraction to index")
        active_job = await self._repository.get_active_indexing_job(
            session,
            workspace_id=workspace_id,
            document_version_id=document_version_id,
        )
        if active_job is not None:
            active_job_id = active_job.id
            await session.commit()
            return active_job_id
        job = DocumentProcessingJob(
            workspace_id=workspace_id,
            document_version_id=document_version_id,
            job_type="document_indexing",
            status=ProcessingJobStatus.QUEUED.value,
            attempt_count=0,
        )
        document.status = DocumentStatus.INDEXING.value
        session.add(job)
        await session.flush()
        job_id = job.id
        await session.commit()
        return job_id

    async def process(self, session: AsyncSession, job_id: UUID) -> None:
        source = await self._repository.get_job_source(session, job_id)
        if source is None:
            raise DocumentIndexingFailure("Processing job source is unavailable")
        job, _, _ = source
        if job.job_type == "document_index_delete":
            await self._remove_document_indexes(session, job_id)
            return
        if job.job_type != "document_indexing":
            raise DocumentIndexingFailure("Unsupported document indexing job")
        await self._lifecycle.start_indexing(session, job_id)
        try:
            job, version, document = await self._require_job_source(session, job_id)
            chunking_document = await self._repository.load_chunking_document(
                session,
                workspace_id=job.workspace_id,
                document_id=document.id,
                document_version_id=version.id,
            )
            chunks = self._chunker.chunk(chunking_document)
            if not chunks:
                raise ValueError("Document extraction produced no indexable text or tables")
            embedding_batches = self._embeddings.iter_embed_documents(
                [chunk.text for chunk in chunks]
            )
            try:
                first_batch = await anext(embedding_batches)
            except StopAsyncIteration as exc:
                raise ValueError("Embedding provider returned no batches") from exc
            if len(first_batch.vectors) > len(chunks):
                raise ValueError("Embedding count exceeds the document chunk count")
            await self._repository.replace_chunks(
                session,
                workspace_id=job.workspace_id,
                document_id=document.id,
                document_version_id=version.id,
                embedding_provider=first_batch.space.provider,
                embedding_model=first_batch.space.model,
                chunks=chunks,
            )
            await session.commit()

            await self._vector_index.delete_document_version(
                first_batch.space,
                workspace_id=job.workspace_id,
                document_id=document.id,
                document_version_id=version.id,
            )
            offset = 0
            await self._upsert_chunk_batch(first_batch.space, chunks, first_batch.vectors, offset)
            offset += len(first_batch.vectors)
            async for batch in embedding_batches:
                await self._upsert_chunk_batch(batch.space, chunks, batch.vectors, offset)
                offset += len(batch.vectors)
            if offset != len(chunks):
                raise ValueError("Embedding count does not match the document chunk count")
            await self._lifecycle.mark_ready(session, job_id)
        except asyncio.CancelledError:
            await session.rollback()
            await self._lifecycle.mark_failed(
                session,
                job_id,
                ProcessingFailureCode.PROCESSING_FAILED,
                retryable=True,
            )
            raise
        except (
            ProviderError,
            VectorIndexError,
            SQLAlchemyError,
            OSError,
            RuntimeError,
            ValueError,
        ) as exc:
            await session.rollback()
            await self._lifecycle.mark_failed(
                session,
                job_id,
                ProcessingFailureCode.PROCESSING_FAILED,
                retryable=isinstance(
                    exc,
                    (ProviderError, VectorIndexError, SQLAlchemyError, OSError, RuntimeError),
                )
                and not isinstance(
                    exc,
                    (
                        ProviderConfigurationError,
                        ProviderAuthenticationError,
                        ProviderBadRequestError,
                        ProviderNotFoundError,
                    ),
                ),
            )
            raise DocumentIndexingFailure("Document indexing failed") from exc

    async def _upsert_chunk_batch(
        self,
        space: EmbeddingSpace,
        chunks: list[IndexedChunk],
        vectors: list[list[float]],
        offset: int,
    ) -> None:
        if not vectors:
            raise ValueError("Embedding batch contains no vectors")
        if len(chunks[offset : offset + len(vectors)]) != len(vectors):
            raise ValueError("Embedding batch does not match available document chunks")
        for batch_offset in range(0, len(vectors), self._vector_batch_size):
            batch_end = batch_offset + self._vector_batch_size
            chunk_batch = chunks[offset + batch_offset : offset + batch_end]
            vector_batch = vectors[batch_offset:batch_end]
            await self._vector_index.upsert(
                space,
                [
                    VectorPoint(
                        chunk_id=chunk.chunk_id,
                        workspace_id=chunk.workspace_id,
                        document_id=chunk.document_id,
                        document_version_id=chunk.document_version_id,
                        page_id=chunk.page_id,
                        page_number=chunk.page_number,
                        source_table_id=chunk.source_table_id,
                        section=chunk.section,
                        content_hash=chunk.content_hash,
                        source_type=chunk.source_type,
                        extraction_metadata=chunk.extraction_metadata,
                        embedding_provider=space.provider,
                        embedding_model=space.model,
                        indexing_version=chunk.indexing_version,
                        text=chunk.text,
                        vector=vector,
                    )
                    for chunk, vector in zip(chunk_batch, vector_batch, strict=True)
                ],
            )

    async def _remove_document_indexes(self, session: AsyncSession, job_id: UUID) -> None:
        job = await session.get(DocumentProcessingJob, job_id, with_for_update=True)
        if (
            job is None
            or job.job_type != "document_index_delete"
            or job.status != ProcessingJobStatus.QUEUED.value
        ):
            raise DocumentIndexingFailure("Document index cleanup job is not queued")
        source = await self._repository.get_job_source(session, job_id)
        if source is None:
            raise DocumentIndexingFailure("Index cleanup source is unavailable")
        _, version, document = source
        if document.deleted_at is None:
            raise DocumentIndexingFailure("Index cleanup is only valid for a deleted document")
        job.status = ProcessingJobStatus.RUNNING.value
        job.attempt_count += 1
        job.error_code = None
        await session.commit()
        try:
            await self._vector_index.delete_document(
                workspace_id=job.workspace_id,
                document_id=document.id,
            )
            await self._repository.delete_version_chunks(
                session,
                workspace_id=job.workspace_id,
                document_version_id=version.id,
            )
            job = await session.get(DocumentProcessingJob, job_id, with_for_update=True)
            if job is None:
                raise DocumentIndexingFailure("Index cleanup job disappeared")
            job.status = ProcessingJobStatus.SUCCEEDED.value
            job.error_code = None
            await session.commit()
        except asyncio.CancelledError:
            await session.rollback()
            job = await session.get(DocumentProcessingJob, job_id, with_for_update=True)
            if job is not None:
                if job.attempt_count < MAX_INDEX_DELETE_ATTEMPTS:
                    job.status = ProcessingJobStatus.QUEUED.value
                    job.error_code = "index_deletion_interrupted"
                    job.available_at = utc_now() + timedelta(
                        seconds=min(
                            2 ** max(job.attempt_count - 1, 0),
                            MAX_RETRY_DELAY_SECONDS,
                        )
                    )
                else:
                    job.status = ProcessingJobStatus.FAILED.value
                    job.error_code = "index_deletion_failed"
                    job.dead_lettered_at = utc_now()
                await session.commit()
            raise
        except (VectorIndexError, SQLAlchemyError, OSError, RuntimeError) as exc:
            await session.rollback()
            job = await session.get(DocumentProcessingJob, job_id, with_for_update=True)
            if job is not None:
                if job.attempt_count < MAX_INDEX_DELETE_ATTEMPTS:
                    job.status = ProcessingJobStatus.QUEUED.value
                    job.error_code = "index_deletion_retry"
                    job.available_at = utc_now() + timedelta(
                        seconds=min(
                            2 ** max(job.attempt_count - 1, 0),
                            MAX_RETRY_DELAY_SECONDS,
                        )
                    )
                else:
                    job.status = ProcessingJobStatus.FAILED.value
                    job.error_code = "index_deletion_failed"
                    job.dead_lettered_at = utc_now()
                await session.commit()
            raise DocumentIndexingFailure("Document index cleanup failed") from exc

    async def _require_job_source(
        self,
        session: AsyncSession,
        job_id: UUID,
    ) -> tuple[DocumentProcessingJob, DocumentVersion, Document]:
        source = await self._repository.get_job_source(session, job_id)
        if source is None:
            raise ValueError("Processing job source is unavailable")
        return source
