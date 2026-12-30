"""Workspace-scoped canonical chunks used by BM25 and citation resolution."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.persistence.models import (
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentVersion,
)
from finrag_core.retrieval.bm25 import BM25Document
from finrag_core.retrieval.schemas import RetrievalFilters


class RetrievalCorpusLimitError(RuntimeError):
    """Raised when a workspace BM25 corpus exceeds its configured in-memory bound."""


class DocumentRetrievalRepository:
    async def load_workspace_chunks(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        filters: RetrievalFilters,
        max_chunks: int,
    ) -> list[BM25Document]:
        if max_chunks < 1:
            raise ValueError("max_chunks must be positive")
        statement = (
            select(DocumentChunk, DocumentVersion, Document, DocumentPage.page_number)
            .join(
                DocumentVersion,
                (DocumentVersion.workspace_id == DocumentChunk.workspace_id)
                & (DocumentVersion.id == DocumentChunk.document_version_id),
            )
            .join(
                Document,
                (Document.workspace_id == DocumentVersion.workspace_id)
                & (Document.id == DocumentVersion.document_id),
            )
            .outerjoin(
                DocumentPage,
                (DocumentPage.workspace_id == DocumentChunk.workspace_id)
                & (DocumentPage.id == DocumentChunk.page_id),
            )
            .where(
                DocumentChunk.workspace_id == workspace_id,
                Document.status == "READY",
                Document.deleted_at.is_(None),
            )
        )
        if filters.document_ids:
            statement = statement.where(DocumentVersion.document_id.in_(filters.document_ids))
        if filters.document_version_ids:
            statement = statement.where(
                DocumentChunk.document_version_id.in_(filters.document_version_ids)
            )
        if filters.source_table_ids:
            statement = statement.where(DocumentChunk.source_table_id.in_(filters.source_table_ids))
        page_number = DocumentChunk.metadata_json["page_number"].as_integer()
        if filters.page_number_from is not None:
            statement = statement.where(page_number >= filters.page_number_from)
        if filters.page_number_to is not None:
            statement = statement.where(page_number <= filters.page_number_to)
        if filters.source_types:
            statement = statement.where(
                DocumentChunk.metadata_json["source_type"].as_string().in_(filters.source_types)
            )
        if filters.sections:
            statement = statement.where(
                DocumentChunk.metadata_json["section"].as_string().in_(filters.sections)
            )
        statement = statement.order_by(DocumentChunk.id).limit(max_chunks + 1)
        rows = (await session.execute(statement)).all()
        if len(rows) > max_chunks:
            raise RetrievalCorpusLimitError(
                "Workspace BM25 corpus exceeds the configured in-memory retrieval limit"
            )

        chunks: list[BM25Document] = []
        for chunk, version, document, joined_page_number in rows:
            metadata = chunk.metadata_json
            page_value = metadata.get("page_number")
            page_number_value = (
                page_value
                if isinstance(page_value, int) and not isinstance(page_value, bool)
                else joined_page_number
            )
            if not isinstance(page_number_value, int) or page_number_value < 1:
                continue
            source_type = metadata.get("source_type")
            section = metadata.get("section")
            chunks.append(
                BM25Document(
                    workspace_id=chunk.workspace_id,
                    chunk_id=chunk.id,
                    document_id=version.document_id,
                    document_version_id=version.id,
                    page_number=page_number_value,
                    section=section if isinstance(section, str) else None,
                    source_type=source_type if isinstance(source_type, str) else "page_text",
                    text=chunk.text,
                    metadata={
                        **metadata,
                        "filename": document.original_filename,
                        "document_title": (
                            document.metadata_json.get("title")
                            if isinstance(document.metadata_json.get("title"), str)
                            else document.original_filename
                        ),
                        "document_version": version.version_number,
                        "source_table_id": (
                            str(chunk.source_table_id) if chunk.source_table_id else None
                        ),
                        "content_hash": metadata.get("content_hash", ""),
                    },
                )
            )
        return chunks
