import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.authentication.schemas import WorkspaceRole
from finrag_core.persistence.base import utc_now
from finrag_core.persistence.models import (
    AuditEvent,
    AuthenticationAuditEvent,
    Role,
    User,
    Workspace,
    WorkspaceInvitation,
    WorkspaceMembership,
)

INVITATION_LIFETIME = timedelta(days=7)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class InsufficientWorkspaceRoleError(Exception):
    """Raised when the principal lacks the requested workspace role."""


class InvalidInvitationError(Exception):
    """Raised for invalid, expired, revoked, or mismatched invitations."""


@dataclass(frozen=True)
class AuthorizedWorkspace:
    workspace: Workspace
    role: WorkspaceRole


@dataclass(frozen=True)
class InvitationIssue:
    invitation: WorkspaceInvitation
    token: str


class WorkspaceAuthorizationService:
    async def authorize(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        workspace_id: UUID,
        allowed_roles: set[WorkspaceRole] | None = None,
    ) -> AuthorizedWorkspace:
        user = await session.scalar(
            select(User).where(
                User.id == user_id,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
        )
        workspace = await session.scalar(
            select(Workspace).where(
                Workspace.id == workspace_id,
                Workspace.deleted_at.is_(None),
            )
        )
        role_name: str | None = None
        if user is not None and workspace is not None:
            if workspace.owner_user_id == user_id:
                role_name = WorkspaceRole.OWNER.value
            else:
                role_name = await session.scalar(
                    select(Role.name)
                    .join(WorkspaceMembership, WorkspaceMembership.role_id == Role.id)
                    .where(
                        WorkspaceMembership.workspace_id == workspace.id,
                        WorkspaceMembership.user_id == user.id,
                        Role.is_system.is_(True),
                    )
                )
        try:
            role = WorkspaceRole(role_name) if role_name is not None else None
        except ValueError:
            role = None
        if user is None or workspace is None or role is None:
            raise InsufficientWorkspaceRoleError
        if allowed_roles is not None and role not in allowed_roles:
            raise InsufficientWorkspaceRoleError
        return AuthorizedWorkspace(workspace=workspace, role=role)

    async def list_accessible(
        self, session: AsyncSession, user_id: UUID
    ) -> list[tuple[Workspace, WorkspaceRole]]:
        user = await session.scalar(
            select(User).where(
                User.id == user_id,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
            )
        )
        if user is None:
            return []
        memberships = await session.execute(
            select(Workspace, Role.name)
            .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
            .join(Role, Role.id == WorkspaceMembership.role_id)
            .where(
                WorkspaceMembership.user_id == user_id,
                Workspace.deleted_at.is_(None),
                Role.is_system.is_(True),
            )
        )
        accessible: dict[UUID, tuple[Workspace, WorkspaceRole]] = {
            workspace.id: (workspace, WorkspaceRole(role_name))
            for workspace, role_name in memberships
            if role_name in WorkspaceRole._value2member_map_
        }
        owned = await session.scalars(
            select(Workspace).where(
                Workspace.owner_user_id == user_id,
                Workspace.deleted_at.is_(None),
            )
        )
        for workspace in owned:
            accessible[workspace.id] = (workspace, WorkspaceRole.OWNER)
        return sorted(accessible.values(), key=lambda item: (item[0].name, str(item[0].id)))

    async def create_workspace(
        self,
        session: AsyncSession,
        *,
        owner: User,
        name: str,
        slug: str,
    ) -> AuthorizedWorkspace:
        role = await session.scalar(
            select(Role).where(
                Role.name == WorkspaceRole.OWNER.value,
                Role.is_system.is_(True),
            )
        )
        if role is None:
            raise RuntimeError("Built-in workspace roles are missing; apply database migrations")
        workspace = Workspace(
            owner_user_id=owner.id,
            name=name.strip(),
            slug=slug.strip(),
        )
        session.add(workspace)
        await session.flush()
        session.add(
            WorkspaceMembership(
                workspace_id=workspace.id,
                user_id=owner.id,
                role_id=role.id,
            )
        )
        session.add(
            AuditEvent(
                workspace_id=workspace.id,
                actor_user_id=owner.id,
                action="workspace.created",
                resource_type="workspace",
                resource_id=str(workspace.id),
                details_json={},
            )
        )
        session.add(
            AuthenticationAuditEvent(
                user_id=owner.id,
                action="workspace.created",
                details_json={"workspace_id": str(workspace.id)},
            )
        )
        await session.commit()
        return AuthorizedWorkspace(workspace=workspace, role=WorkspaceRole.OWNER)

    async def list_members(
        self, session: AsyncSession, *, user_id: UUID, workspace_id: UUID
    ) -> list[tuple[User, WorkspaceRole, datetime]]:
        await self.authorize(session, user_id=user_id, workspace_id=workspace_id)
        result = await session.execute(
            select(User, Role.name, WorkspaceMembership.created_at)
            .join(WorkspaceMembership, WorkspaceMembership.user_id == User.id)
            .join(Role, Role.id == WorkspaceMembership.role_id)
            .where(
                WorkspaceMembership.workspace_id == workspace_id,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
                Role.is_system.is_(True),
            )
            .order_by(User.email)
        )
        return [
            (user, WorkspaceRole(role_name), created_at)
            for user, role_name, created_at in result
            if role_name in WorkspaceRole._value2member_map_
        ]

    async def invite(
        self,
        session: AsyncSession,
        *,
        actor_user_id: UUID,
        workspace_id: UUID,
        email: str,
        role_name: WorkspaceRole,
    ) -> InvitationIssue:
        actor = await self.authorize(
            session,
            user_id=actor_user_id,
            workspace_id=workspace_id,
            allowed_roles={WorkspaceRole.OWNER, WorkspaceRole.ADMIN},
        )
        if role_name is WorkspaceRole.OWNER:
            raise InsufficientWorkspaceRoleError
        if role_name is WorkspaceRole.ADMIN and actor.role is not WorkspaceRole.OWNER:
            raise InsufficientWorkspaceRoleError

        normalized_email = email.strip().lower()
        existing_member_id = await session.scalar(
            select(WorkspaceMembership.id)
            .join(User, User.id == WorkspaceMembership.user_id)
            .where(
                WorkspaceMembership.workspace_id == workspace_id,
                func.lower(User.email) == normalized_email,
            )
        )
        if existing_member_id is not None:
            raise InvalidInvitationError
        now = utc_now()
        existing_invitation_id = await session.scalar(
            select(WorkspaceInvitation.id).where(
                WorkspaceInvitation.workspace_id == workspace_id,
                WorkspaceInvitation.email == normalized_email,
                WorkspaceInvitation.accepted_at.is_(None),
                WorkspaceInvitation.revoked_at.is_(None),
                WorkspaceInvitation.expires_at > now,
            )
        )
        if existing_invitation_id is not None:
            raise InvalidInvitationError
        role = await session.scalar(
            select(Role).where(Role.name == role_name.value, Role.is_system.is_(True))
        )
        if role is None:
            raise RuntimeError("Built-in workspace roles are missing; apply database migrations")

        token = secrets.token_urlsafe(32)
        invitation = WorkspaceInvitation(
            id=uuid4(),
            workspace_id=workspace_id,
            invited_by_user_id=actor_user_id,
            role_id=role.id,
            email=normalized_email,
            token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
            expires_at=now + INVITATION_LIFETIME,
        )
        session.add(invitation)
        session.add(
            AuditEvent(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="workspace.invitation_created",
                resource_type="workspace_invitation",
                resource_id=str(invitation.id),
                details_json={"role": role_name.value},
            )
        )
        session.add(
            AuthenticationAuditEvent(
                user_id=actor_user_id,
                action="workspace.invitation_created",
                details_json={"workspace_id": str(workspace_id), "role": role_name.value},
            )
        )
        await session.commit()
        return InvitationIssue(invitation=invitation, token=token)

    async def accept_invitation(
        self,
        session: AsyncSession,
        *,
        user: User,
        token: str,
    ) -> WorkspaceMembership:
        invitation_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        invitation = await session.scalar(
            select(WorkspaceInvitation)
            .where(
                WorkspaceInvitation.token_hash == invitation_hash,
                WorkspaceInvitation.accepted_at.is_(None),
                WorkspaceInvitation.revoked_at.is_(None),
            )
            .with_for_update()
        )
        now = utc_now()
        if (
            invitation is None
            or _as_utc(invitation.expires_at) <= now
            or invitation.email != user.email.lower()
            or not user.is_active
            or user.deleted_at is not None
        ):
            raise InvalidInvitationError
        workspace_exists = await session.scalar(
            select(Workspace.id).where(
                Workspace.id == invitation.workspace_id,
                Workspace.deleted_at.is_(None),
            )
        )
        if workspace_exists is None:
            raise InvalidInvitationError
        existing_membership = await session.scalar(
            select(WorkspaceMembership.id).where(
                WorkspaceMembership.workspace_id == invitation.workspace_id,
                WorkspaceMembership.user_id == user.id,
            )
        )
        if existing_membership is not None:
            raise InvalidInvitationError

        invitation.accepted_at = now
        membership = WorkspaceMembership(
            workspace_id=invitation.workspace_id,
            user_id=user.id,
            role_id=invitation.role_id,
        )
        session.add(membership)
        session.add(
            AuditEvent(
                workspace_id=invitation.workspace_id,
                actor_user_id=user.id,
                action="workspace.invitation_accepted",
                resource_type="workspace_invitation",
                resource_id=str(invitation.id),
                details_json={},
            )
        )
        session.add(
            AuthenticationAuditEvent(
                user_id=user.id,
                action="workspace.invitation_accepted",
                details_json={"workspace_id": str(invitation.workspace_id)},
            )
        )
        await session.commit()
        return membership

    async def change_member_role(
        self,
        session: AsyncSession,
        *,
        actor_user_id: UUID,
        workspace_id: UUID,
        member_user_id: UUID,
        role_name: WorkspaceRole,
    ) -> None:
        actor = await self.authorize(
            session,
            user_id=actor_user_id,
            workspace_id=workspace_id,
            allowed_roles={WorkspaceRole.OWNER, WorkspaceRole.ADMIN},
        )
        if role_name is WorkspaceRole.OWNER or (
            role_name is WorkspaceRole.ADMIN and actor.role is not WorkspaceRole.OWNER
        ):
            raise InsufficientWorkspaceRoleError
        if actor.workspace.owner_user_id == member_user_id:
            raise InsufficientWorkspaceRoleError

        membership = await session.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == member_user_id,
            )
        )
        role = await session.scalar(
            select(Role).where(Role.name == role_name.value, Role.is_system.is_(True))
        )
        if membership is None or role is None:
            raise InsufficientWorkspaceRoleError
        member_role_name = await session.scalar(
            select(Role.name).where(Role.id == membership.role_id)
        )
        if actor.role is WorkspaceRole.ADMIN and member_role_name == WorkspaceRole.ADMIN.value:
            raise InsufficientWorkspaceRoleError
        membership.role_id = role.id
        session.add(
            AuditEvent(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="workspace.member_role_changed",
                resource_type="user",
                resource_id=str(member_user_id),
                details_json={"role": role_name.value},
            )
        )
        session.add(
            AuthenticationAuditEvent(
                user_id=actor_user_id,
                action="workspace.member_role_changed",
                details_json={
                    "workspace_id": str(workspace_id),
                    "member_user_id": str(member_user_id),
                    "role": role_name.value,
                },
            )
        )
        await session.commit()

    async def remove_member(
        self,
        session: AsyncSession,
        *,
        actor_user_id: UUID,
        workspace_id: UUID,
        member_user_id: UUID,
    ) -> bool:
        actor = await self.authorize(
            session,
            user_id=actor_user_id,
            workspace_id=workspace_id,
            allowed_roles={WorkspaceRole.OWNER, WorkspaceRole.ADMIN},
        )
        if actor.workspace.owner_user_id == member_user_id:
            raise InsufficientWorkspaceRoleError
        membership = await session.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == member_user_id,
            )
        )
        if membership is None:
            return False
        member_role_name = await session.scalar(
            select(Role.name).where(Role.id == membership.role_id)
        )
        if actor.role is WorkspaceRole.ADMIN and member_role_name == WorkspaceRole.ADMIN.value:
            raise InsufficientWorkspaceRoleError
        await session.delete(membership)
        session.add(
            AuditEvent(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="workspace.member_removed",
                resource_type="user",
                resource_id=str(member_user_id),
                details_json={},
            )
        )
        session.add(
            AuthenticationAuditEvent(
                user_id=actor_user_id,
                action="workspace.member_removed",
                details_json={
                    "workspace_id": str(workspace_id),
                    "member_user_id": str(member_user_id),
                },
            )
        )
        await session.commit()
        return True

    async def revoke_invitation(
        self,
        session: AsyncSession,
        *,
        actor_user_id: UUID,
        workspace_id: UUID,
        invitation_id: UUID,
    ) -> bool:
        await self.authorize(
            session,
            user_id=actor_user_id,
            workspace_id=workspace_id,
            allowed_roles={WorkspaceRole.OWNER, WorkspaceRole.ADMIN},
        )
        invitation = await session.scalar(
            select(WorkspaceInvitation).where(
                WorkspaceInvitation.id == invitation_id,
                WorkspaceInvitation.workspace_id == workspace_id,
                WorkspaceInvitation.accepted_at.is_(None),
                WorkspaceInvitation.revoked_at.is_(None),
            )
        )
        if invitation is None:
            return False
        invitation.revoked_at = utc_now()
        session.add(
            AuditEvent(
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                action="workspace.invitation_revoked",
                resource_type="workspace_invitation",
                resource_id=str(invitation.id),
                details_json={},
            )
        )
        session.add(
            AuthenticationAuditEvent(
                user_id=actor_user_id,
                action="workspace.invitation_revoked",
                details_json={"workspace_id": str(workspace_id)},
            )
        )
        await session.commit()
        return True
