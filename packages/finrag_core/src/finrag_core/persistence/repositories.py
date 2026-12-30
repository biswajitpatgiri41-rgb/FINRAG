from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .models import (
    ConversationSession,
    Document,
    DocumentVersion,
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
            .options(selectinload(Document.versions))
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list(result)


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
