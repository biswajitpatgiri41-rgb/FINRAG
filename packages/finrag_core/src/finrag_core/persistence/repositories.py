from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import ConversationSession, Document, User, Workspace, WorkspaceMembership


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
        statement = select(Document).where(
            Document.workspace_id == workspace_id,
            Document.id == document_id,
            Document.deleted_at.is_(None),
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
            .limit(limit)
            .offset(offset)
        )
        result = await session.scalars(statement)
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
