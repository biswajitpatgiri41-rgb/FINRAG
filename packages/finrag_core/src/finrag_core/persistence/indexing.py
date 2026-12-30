"""Workspace-scoped persistence operations for document indexing."""

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.ingestion.chunker import (
    ChunkingDocument,
    ChunkPage,
    ChunkTable,
    IndexedChunk,
)
from finrag_core.persistence.models import (
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentProcessingJob,
    DocumentTable,
    DocumentVersion,
)
from finrag_core.retrieval.bm25 import tokenize


class DocumentIndexingRepository:
    async def lock_reindex_target(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        document_id: UUID,
        document_version_id: UUID,
    ) -> tuple[Document, DocumentVersion] | None:
        result = await session.execute(
            select(Document, DocumentVersion)
            .join(
                DocumentVersion,
                (DocumentVersion.workspace_id == Document.workspace_id)
                & (DocumentVersion.document_id == Document.id),
            )
            .where(
                Document.workspace_id == workspace_id,
                Document.id == document_id,
                DocumentVersion.id == document_version_id,
                Document.deleted_at.is_(None),
            )
            .with_for_update()
        )
        return result.one_or_none()

    async def get_active_indexing_job(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        document_version_id: UUID,
    ) -> DocumentProcessingJob | None:
        return await session.scalar(
            select(DocumentProcessingJob)
            .where(
                DocumentProcessingJob.workspace_id == workspace_id,
                DocumentProcessingJob.document_version_id == document_version_id,
                DocumentProcessingJob.job_type == "document_indexing",
                DocumentProcessingJob.status.in_(("queued", "running")),
            )
            .order_by(DocumentProcessingJob.created_at, DocumentProcessingJob.id)
            .limit(1)
        )

    async def get_job_source(
        self,
        session: AsyncSession,
        job_id: UUID,
    ) -> tuple[DocumentProcessingJob, DocumentVersion, Document] | None:
        result = await session.execute(
            select(DocumentProcessingJob, DocumentVersion, Document)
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
            .where(DocumentProcessingJob.id == job_id)
        )
        return result.one_or_none()

    async def load_chunking_document(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        document_id: UUID,
        document_version_id: UUID,
    ) -> ChunkingDocument:
        version = await session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.workspace_id == workspace_id,
                DocumentVersion.document_id == document_id,
                DocumentVersion.id == document_version_id,
            )
        )
        if version is None:
            raise ValueError("Document version is not available in the processing workspace")
        page_rows = await session.scalars(
            select(DocumentPage)
            .where(
                DocumentPage.workspace_id == workspace_id,
                DocumentPage.document_version_id == document_version_id,
            )
            .order_by(DocumentPage.page_number)
        )
        table_rows = await session.scalars(
            select(DocumentTable)
            .where(
                DocumentTable.workspace_id == workspace_id,
                DocumentTable.document_version_id == document_version_id,
            )
            .order_by(DocumentTable.table_number)
        )
        return ChunkingDocument(
            workspace_id=workspace_id,
            document_id=document_id,
            document_version_id=document_version_id,
            pages=[
                ChunkPage(
                    page_id=page.id,
                    page_number=page.page_number,
                    text=page.text,
                    extraction_metadata=page.metadata_json,
                )
                for page in page_rows
            ],
            tables=[
                ChunkTable(
                    table_id=table.id,
                    table_number=table.table_number,
                    caption=table.caption,
                    cells=table.cells_json,
                    extraction_metadata=table.metadata_json,
                )
                for table in table_rows
            ],
        )

    async def replace_chunks(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        document_id: UUID,
        document_version_id: UUID,
        embedding_provider: str,
        embedding_model: str,
        chunks: list[IndexedChunk],
    ) -> None:
        if any(
            chunk.workspace_id != workspace_id
            or chunk.document_id != document_id
            or chunk.document_version_id != document_version_id
            for chunk in chunks
        ):
            raise ValueError("Index chunks contain mismatched document provenance")
        await session.execute(
            delete(DocumentChunk).where(
                DocumentChunk.workspace_id == workspace_id,
                DocumentChunk.document_version_id == document_version_id,
            )
        )
        for chunk in chunks:
            session.add(
                DocumentChunk(
                    id=chunk.chunk_id,
                    workspace_id=workspace_id,
                    document_version_id=document_version_id,
                    page_id=chunk.page_id,
                    source_table_id=chunk.source_table_id,
                    chunk_index=chunk.chunk_index,
                    text=chunk.text,
                    token_count=chunk.token_count,
                    metadata_json={
                        "page_number": chunk.page_number,
                        "source_table_id": (
                            str(chunk.source_table_id) if chunk.source_table_id else None
                        ),
                        "section": chunk.section,
                        "source_type": chunk.source_type,
                        "content_hash": chunk.content_hash,
                        "extraction_metadata": chunk.extraction_metadata,
                        "embedding_provider": embedding_provider,
                        "embedding_model": embedding_model,
                        "indexing_version": chunk.indexing_version,
                        "bm25_tokens": tokenize(chunk.text),
                    },
                )
            )
        await session.flush()

    async def has_version_chunks(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        document_version_id: UUID,
    ) -> bool:
        chunk_id = await session.scalar(
            select(DocumentChunk.id)
            .where(
                DocumentChunk.workspace_id == workspace_id,
                DocumentChunk.document_version_id == document_version_id,
            )
            .limit(1)
        )
        return chunk_id is not None

    async def delete_version_chunks(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        document_version_id: UUID,
    ) -> None:
        await session.execute(
            delete(DocumentChunk).where(
                DocumentChunk.workspace_id == workspace_id,
                DocumentChunk.document_version_id == document_version_id,
            )
        )
