from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from .models import Workspace
from .repositories import WorkspaceRepository


class WorkspaceAccessService:
    def __init__(self, repository: WorkspaceRepository | None = None) -> None:
        self._repository = repository or WorkspaceRepository()

    async def get_accessible_workspace(
        self, session: AsyncSession, workspace_id: UUID, user_id: UUID
    ) -> Workspace | None:
        return await self._repository.get_accessible(session, workspace_id, user_id)
