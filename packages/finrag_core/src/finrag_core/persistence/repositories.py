from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from finrag_core.ingestion.schemas import DocumentExtraction
from finrag_core.persistence.base import utc_now

from .models import (
    ChatMessage,
    ConversationSession,
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentProcessingJob,
    DocumentTable,
    DocumentVersion,
    ToolExecution,
    User,
    Workspace,
    WorkspaceMembership,
)


class WorkspaceRepository:
    async def get_accessible(
        self, session: AsyncSession, workspace_id: UUID, user_id: UUID
    ) -> Workspace | None:
        active_user_exists = (
            select(User.id)
            .where(
                User.id == user_id,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
            .exists()
        )
        membership_exists = (
            select(WorkspaceMembership.id)
            .where(
                WorkspaceMembership.workspace_id == Workspace.id,
                WorkspaceMembership.user_id == user_id,
            )
            .exists()
        )
        statement = select(Workspace).where(
            Workspace.id == workspace_id,
            Workspace.deleted_at.is_(None),
            active_user_exists,
            or_(Workspace.owner_user_id == user_id, membership_exists),
        )
        return await session.scalar(statement)


class DocumentRepository:
    def __init__(self, workspace_repository: WorkspaceRepository | None = None) -> None:
        self._workspace_repository = workspace_repository or WorkspaceRepository()

    async def get(
        self, session: AsyncSession, workspace_id: UUID, user_id: UUID, document_id: UUID
    ) -> Document | None:
        if await self._workspace_repository.get_accessible(session, workspace_id, user_id) is None:
            return None
        statement = (
            select(Document)
            .where(
                Document.workspace_id == workspace_id,
                Document.id == document_id,
                Document.deleted_at.is_(None),
            )
            .options(selectinload(Document.versions).selectinload(DocumentVersion.processing_jobs))
        )
        return await session.scalar(statement)

    async def list_for_workspace(
        self,
        session: AsyncSession,
        workspace_id: UUID,
        user_id: UUID,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Document]:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if offset < 0:
            raise ValueError("offset cannot be negative")
        if await self._workspace_repository.get_accessible(session, workspace_id, user_id) is None:
            return []

        statement = (
            select(Document)
            .where(
                Document.workspace_id == workspace_id,
                Document.deleted_at.is_(None),
            )
            .order_by(Document.created_at.desc(), Document.id)
            .options(selectinload(Document.versions).selectinload(DocumentVersion.processing_jobs))
            .limit(limit)
            .offset(offset)
        )
        result = await session.scalars(statement)
        return list(result)

    async def count_for_workspace(
        self,
        session: AsyncSession,
        workspace_id: UUID,
        user_id: UUID,
    ) -> int:
        if await self._workspace_repository.get_accessible(session, workspace_id, user_id) is None:
            return 0
        count = await session.scalar(
            select(func.count(Document.id)).where(
                Document.workspace_id == workspace_id,
                Document.deleted_at.is_(None),
            )
        )
        return int(count or 0)

    async def lock_accessible_workspace(
        self,
        session: AsyncSession,
        workspace_id: UUID,
        user_id: UUID,
    ) -> Workspace | None:
        if await self._workspace_repository.get_accessible(session, workspace_id, user_id) is None:
            return None
        return await session.scalar(
            select(Workspace)
            .where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None))
            .with_for_update()
        )

    async def get_by_idempotency_key(
        self,
        session: AsyncSession,
        workspace_id: UUID,
        key_hash: str,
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
                DocumentVersion.idempotency_key_hash == key_hash,
            )
            .options(selectinload(Document.versions).selectinload(DocumentVersion.processing_jobs))
        )
        row = result.one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def get_by_checksum(
        self,
        session: AsyncSession,
        workspace_id: UUID,
        checksum: str,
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
                DocumentVersion.content_hash == checksum,
            )
        )
        return result.first()

    async def storage_usage(self, session: AsyncSession, workspace_id: UUID) -> int:
        byte_size = await session.scalar(
            select(func.coalesce(func.sum(DocumentVersion.byte_size), 0)).where(
                DocumentVersion.workspace_id == workspace_id
            )
        )
        return int(byte_size or 0)

    async def list_versions(
        self,
        session: AsyncSession,
        workspace_id: UUID,
        document_id: UUID,
    ) -> list[DocumentVersion]:
        result = await session.scalars(
            select(DocumentVersion)
            .where(
                DocumentVersion.workspace_id == workspace_id,
                DocumentVersion.document_id == document_id,
            )
            .order_by(DocumentVersion.version_number.desc())
        )
        return list(result)

    async def list_expired_deleted(
        self,
        session: AsyncSession,
        *,
        cutoff: datetime,
        limit: int,
    ) -> list[Document]:
        result = await session.scalars(
            select(Document)
            .where(Document.deleted_at.is_not(None), Document.deleted_at <= cutoff)
            .order_by(Document.deleted_at, Document.id)
            .options(selectinload(Document.versions).selectinload(DocumentVersion.processing_jobs))
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list(result)


class DocumentExtractionRepository:
    """Persist version-scoped extraction output for trusted background workers."""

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

    async def replace_extraction(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        extraction: DocumentExtraction,
    ) -> None:
        if any(
            page.document_id != extraction.document_id
            or page.document_version_id != extraction.document_version_id
            for page in extraction.pages
        ) or any(
            table.document_id != extraction.document_id
            or table.document_version_id != extraction.document_version_id
            for table in extraction.tables
        ):
            raise ValueError("Extraction output contains mismatched document provenance")

        version = await session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.workspace_id == workspace_id,
                DocumentVersion.document_id == extraction.document_id,
                DocumentVersion.id == extraction.document_version_id,
            )
        )
        if version is None:
            raise ValueError("Document version is not available in the processing workspace")
        document = await session.scalar(
            select(Document)
            .where(
                Document.workspace_id == workspace_id,
                Document.id == extraction.document_id,
            )
            .with_for_update()
        )
        if document is None:
            raise ValueError("Document is not available in the processing workspace")

        await session.execute(
            delete(DocumentChunk).where(
                DocumentChunk.workspace_id == workspace_id,
                DocumentChunk.document_version_id == extraction.document_version_id,
            )
        )
        await session.execute(
            delete(DocumentTable).where(
                DocumentTable.workspace_id == workspace_id,
                DocumentTable.document_version_id == extraction.document_version_id,
            )
        )
        await session.execute(
            delete(DocumentPage).where(
                DocumentPage.workspace_id == workspace_id,
                DocumentPage.document_version_id == extraction.document_version_id,
            )
        )

        page_ids: dict[int, UUID] = {}
        for page in extraction.pages:
            page_ids[page.page_number] = page.page_id
            session.add(
                DocumentPage(
                    id=page.page_id,
                    workspace_id=workspace_id,
                    document_version_id=extraction.document_version_id,
                    page_number=page.page_number,
                    text=page.text,
                    extraction_status="warning" if page.warnings else "completed",
                    metadata_json={
                        "layout": [block.model_dump(mode="json") for block in page.layout],
                        "headings": page.headings,
                        "section_path": page.section_path,
                        "table_ids": [str(table_id) for table_id in page.table_ids],
                        "is_scanned": page.is_scanned,
                        "ocr_confidence": page.ocr_confidence,
                        "extraction_quality": page.extraction_quality,
                        "warnings": [warning.model_dump(mode="json") for warning in page.warnings],
                    },
                )
            )
        await session.flush()

        for table in extraction.tables:
            page_id = page_ids.get(table.page_start)
            if page_id is None:
                raise ValueError("Table provenance references a missing source page")
            session.add(
                DocumentTable(
                    id=table.table_id,
                    workspace_id=workspace_id,
                    document_version_id=extraction.document_version_id,
                    page_id=page_id,
                    table_number=table.table_number,
                    caption=table.title,
                    cells_json=[
                        table.column_headers,
                        *[[cell.text for cell in row] for row in table.rows],
                    ],
                    metadata_json={
                        "page_start": table.page_start,
                        "page_end": table.page_end,
                        "page_numbers": table.page_numbers,
                        "column_headers": table.column_headers,
                        "row_labels": table.row_labels,
                        "numeric_values": [
                            [
                                str(cell.numeric_value) if cell.numeric_value is not None else None
                                for cell in row
                            ]
                            for row in table.rows
                        ],
                        "units_by_column": table.units_by_column,
                        "currency_code": table.currency_code,
                        "currency_symbol": table.currency_symbol,
                        "footnotes": table.footnotes,
                        "provenance": [item.model_dump(mode="json") for item in table.provenance],
                        "warnings": [warning.model_dump(mode="json") for warning in table.warnings],
                        "quality_score": table.quality_score,
                        "validation_status": table.validation_status,
                        "source": table.source,
                    },
                )
            )
        version.parser_name = extraction.parser_name
        document.metadata_json = {
            **document.metadata_json,
            "extraction": extraction.document_metadata,
        }
        await session.flush()


class ConversationRepository:
    def __init__(self, workspace_repository: WorkspaceRepository | None = None) -> None:
        self._workspace_repository = workspace_repository or WorkspaceRepository()

    async def get(
        self,
        session: AsyncSession,
        workspace_id: UUID,
        user_id: UUID,
        conversation_id: UUID,
    ) -> ConversationSession | None:
        if await self._workspace_repository.get_accessible(session, workspace_id, user_id) is None:
            return None
        statement = select(ConversationSession).where(
            ConversationSession.workspace_id == workspace_id,
            ConversationSession.id == conversation_id,
            ConversationSession.deleted_at.is_(None),
        )
        return await session.scalar(statement)

    async def list_for_workspace(
        self,
        session: AsyncSession,
        workspace_id: UUID,
        user_id: UUID,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ConversationSession]:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if offset < 0:
            raise ValueError("offset cannot be negative")
        if await self._workspace_repository.get_accessible(session, workspace_id, user_id) is None:
            return []
        result = await session.scalars(
            select(ConversationSession)
            .where(
                ConversationSession.workspace_id == workspace_id,
                ConversationSession.deleted_at.is_(None),
            )
            .order_by(ConversationSession.updated_at.desc(), ConversationSession.id)
            .limit(limit)
            .offset(offset)
        )
        return list(result)

    async def list_messages(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        user_id: UUID,
        conversation_id: UUID,
        limit: int = 500,
    ) -> list[ChatMessage]:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if await self.get(session, workspace_id, user_id, conversation_id) is None:
            return []
        rows = await session.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.workspace_id == workspace_id,
                ChatMessage.conversation_session_id == conversation_id,
            )
            .order_by(ChatMessage.sequence_number.desc())
            .limit(limit)
        )
        return list(reversed(list(rows)))

    async def list_tool_executions(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        user_id: UUID,
        conversation_id: UUID,
        limit: int = 100,
    ) -> list[ToolExecution]:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if await self.get(session, workspace_id, user_id, conversation_id) is None:
            return []
        rows = await session.scalars(
            select(ToolExecution)
            .where(
                ToolExecution.workspace_id == workspace_id,
                ToolExecution.conversation_session_id == conversation_id,
            )
            .order_by(ToolExecution.created_at, ToolExecution.id)
            .limit(limit)
        )
        return list(rows)

    async def soft_delete(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        user_id: UUID,
        conversation_id: UUID,
    ) -> bool:
        if await self._workspace_repository.get_accessible(session, workspace_id, user_id) is None:
            return False
        conversation = await session.scalar(
            select(ConversationSession)
            .where(
                ConversationSession.workspace_id == workspace_id,
                ConversationSession.id == conversation_id,
                ConversationSession.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if conversation is None:
            return False
        conversation.deleted_at = utc_now()
        await session.commit()
        return True
