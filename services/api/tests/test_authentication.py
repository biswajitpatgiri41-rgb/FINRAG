import asyncio
import importlib
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from finrag_core.authentication.schemas import WorkspaceRole
from finrag_core.authentication.service import (
    AuthenticationService,
    InvalidCredentialsError,
    InvalidSessionError,
    SessionCredentials,
)
from finrag_core.authentication.workspaces import (
    InsufficientWorkspaceRoleError,
    InvalidInvitationError,
    WorkspaceAuthorizationService,
)
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import (
    AuthSession,
    AuthThrottle,
    Base,
    ConversationSession,
    Document,
    Role,
    User,
    Workspace,
    WorkspaceInvitation,
    WorkspaceMembership,
)
from finrag_core.persistence.repositories import ConversationRepository, DocumentRepository
from sqlalchemy import event, select
from sqlalchemy.engine.interfaces import DBAPIConnection

API_DIRECTORY = Path(__file__).resolve().parents[1]
TOKEN_PEPPER = "test-authentication-token-pepper-is-long-enough"


def test_insecure_session_cookies_are_restricted_to_loopback_development() -> None:
    from finrag_api.core.config import Settings
    from pydantic import ValidationError

    def settings_for(
        environment: Literal["development", "test", "staging", "production"],
        origin: str,
    ) -> Settings:
        return Settings.model_validate(
            {
                "FINRAG_ENV": environment,
                "FINRAG_WEB_ORIGIN": origin,
                "SESSION_COOKIE_SECURE": False,
            }
        )

    local_settings = Settings.model_validate(
        {
            "FINRAG_ENV": "development",
            "FINRAG_WEB_ORIGIN": "http://localhost:3000",
            "SESSION_COOKIE_SECURE": False,
        }
    )
    assert local_settings.session_cookie_secure is False

    rejected_settings: tuple[tuple[Literal["development", "staging", "production"], str], ...] = (
        ("production", "https://finrag.example"),
        ("staging", "https://staging.finrag.example"),
        ("development", "https://finrag.example"),
        ("development", "http://192.0.2.10:3000"),
    )
    for environment, origin in rejected_settings:
        with pytest.raises(ValidationError, match="SESSION_COOKIE_SECURE=false"):
            settings_for(environment, origin)

    secure_production = Settings.model_validate(
        {
            "FINRAG_ENV": "production",
            "FINRAG_WEB_ORIGIN": "https://finrag.example",
            "SESSION_COOKIE_SECURE": True,
        }
    )
    assert secure_production.session_cookie_secure is True


def test_auth_cookies_are_secure_when_production_settings_are_secure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import Response
    from finrag_api.api.v1 import auth as auth_api
    from finrag_api.core.config import Settings

    settings = Settings.model_validate(
        {
            "FINRAG_ENV": "production",
            "FINRAG_WEB_ORIGIN": "https://finrag.example",
            "SESSION_COOKIE_SECURE": True,
        }
    )
    monkeypatch.setattr(auth_api, "get_settings", lambda: settings)
    now = datetime.now(UTC)
    credentials = SessionCredentials(
        session_id=uuid4(),
        access_token="access-token",
        refresh_token="refresh-token",
        csrf_token="csrf-token",
        access_expires_at=now + timedelta(minutes=5),
        expires_at=now + timedelta(days=1),
    )
    response = Response()
    auth_api._set_auth_cookies(response, credentials)

    cookie_headers = response.headers.getlist("set-cookie")
    assert len(cookie_headers) == 3
    assert all("secure" in cookie.lower() for cookie in cookie_headers)


@pytest_asyncio.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(f"sqlite+aiosqlite:///{(tmp_path / 'auth.db').as_posix()}")

    @event.listens_for(database.engine.sync_engine, "connect")
    def enable_foreign_keys(connection: DBAPIConnection, _: object) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield database
    await database.dispose()


async def _seed_roles(session) -> dict[WorkspaceRole, Role]:
    roles = {name: Role(name=name, description=name, is_system=True) for name in WorkspaceRole}
    session.add_all(roles.values())
    await session.flush()
    return roles


@pytest.mark.asyncio
async def test_refresh_rotation_replay_revokes_session(database: Database) -> None:
    auth = AuthenticationService(TOKEN_PEPPER)
    async with database.session_factory() as session:
        assert await auth.register(
            session,
            email="rotation@example.test",
            display_name="Rotation",
            password="a-very-long-password-123",
        )
    async with database.session_factory() as session:
        user, original = await auth.login(
            session,
            email="rotation@example.test",
            password="a-very-long-password-123",
            remote_ip="127.0.0.1",
        )
        principal = await auth.resolve_access_token(session, original.access_token)
        assert principal is not None
        assert auth.verify_csrf(principal.session, original.csrf_token)
        assert principal.session.refresh_token_hash != original.refresh_token

    async with database.session_factory() as session:
        _, rotated = await auth.refresh(
            session,
            refresh_token=original.refresh_token,
            csrf_token=original.csrf_token,
        )
        assert await auth.resolve_access_token(session, original.access_token) is None
        assert await auth.resolve_access_token(session, rotated.access_token) is not None

    async with database.session_factory() as session:
        with pytest.raises(InvalidSessionError):
            await auth.refresh(
                session,
                refresh_token=original.refresh_token,
                csrf_token=original.csrf_token,
            )
        assert await auth.resolve_access_token(session, rotated.access_token) is None
        auth_session = await session.get(AuthSession, rotated.session_id)
        assert auth_session is not None
        assert auth_session.revoked_at is not None
        assert await session.get(User, user.id) is not None


@pytest.mark.asyncio
async def test_password_reset_revokes_existing_sessions(database: Database) -> None:
    auth = AuthenticationService(TOKEN_PEPPER)
    async with database.session_factory() as session:
        assert await auth.register(
            session,
            email="reset@example.test",
            display_name="Reset",
            password="old-very-long-password-123",
        )
    async with database.session_factory() as session:
        _, credentials = await auth.login(
            session,
            email="reset@example.test",
            password="old-very-long-password-123",
            remote_ip="127.0.0.1",
        )
    async with database.session_factory() as session:
        reset = await auth.request_password_reset(session, "reset@example.test")
        assert reset is not None
        assert reset.token
        assert await auth.reset_password(
            session,
            token=reset.token,
            new_password="new-very-long-password-456",
        )
        assert await auth.resolve_access_token(session, credentials.access_token) is None
    async with database.session_factory() as session:
        user, _ = await auth.login(
            session,
            email="reset@example.test",
            password="new-very-long-password-456",
            remote_ip="127.0.0.1",
        )
        assert user.email == "reset@example.test"


@pytest.mark.asyncio
async def test_login_throttle_blocks_repeated_bad_passwords(database: Database) -> None:
    auth = AuthenticationService(TOKEN_PEPPER)
    async with database.session_factory() as session:
        assert await auth.register(
            session,
            email="throttle@example.test",
            display_name="Throttle",
            password="a-very-long-password-123",
        )
    for _ in range(5):
        async with database.session_factory() as session:
            with pytest.raises(InvalidCredentialsError):
                await auth.login(
                    session,
                    email="throttle@example.test",
                    password="incorrect-password",
                    remote_ip="127.0.0.1",
                )
    async with database.session_factory() as session:
        with pytest.raises(InvalidCredentialsError):
            await auth.login(
                session,
                email="throttle@example.test",
                password="a-very-long-password-123",
                remote_ip="127.0.0.1",
            )
        throttles = await session.scalars(select(AuthThrottle))
        assert any(item.locked_until is not None for item in throttles)


@pytest.mark.asyncio
async def test_document_conversation_isolation_rbac_and_revocation(database: Database) -> None:
    authz = WorkspaceAuthorizationService()
    documents = DocumentRepository()
    conversations = ConversationRepository()
    async with database.session_factory() as session:
        roles = await _seed_roles(session)
        owner_a = User(email="owner-a@example.test", display_name="Owner A")
        owner_b = User(email="owner-b@example.test", display_name="Owner B")
        viewer = User(email="viewer@example.test", display_name="Viewer")
        workspace_a = Workspace(name="Workspace A", slug="workspace-a", owner=owner_a)
        workspace_b = Workspace(name="Workspace B", slug="workspace-b", owner=owner_b)
        session.add_all([owner_a, owner_b, viewer, workspace_a, workspace_b])
        await session.flush()
        viewer_membership = WorkspaceMembership(
            workspace_id=workspace_a.id,
            user_id=viewer.id,
            role_id=roles[WorkspaceRole.VIEWER].id,
        )
        session.add(viewer_membership)
        document_b = Document(
            workspace_id=workspace_b.id,
            original_filename="private.pdf",
            storage_key="workspace-b/private.pdf",
            media_type="application/pdf",
        )
        conversation_b = ConversationSession(
            workspace_id=workspace_b.id,
            owner_user_id=owner_b.id,
            title="Private research",
        )
        session.add_all([document_b, conversation_b])
        await session.flush()
        user_a_id = owner_a.id
        owner_b_id = owner_b.id
        viewer_id = viewer.id
        workspace_a_id = workspace_a.id
        workspace_b_id = workspace_b.id
        document_b_id = document_b.id
        conversation_b_id = conversation_b.id
        await session.commit()

    async with database.session_factory() as session:
        assert await documents.get(session, workspace_b_id, user_a_id, document_b_id) is None
        assert (
            await conversations.get(session, workspace_b_id, user_a_id, conversation_b_id) is None
        )
        assert await documents.list_for_workspace(session, workspace_b_id, user_a_id) == []
        assert await conversations.list_for_workspace(session, workspace_b_id, user_a_id) == []
        with pytest.raises(InsufficientWorkspaceRoleError):
            await authz.remove_member(
                session,
                actor_user_id=viewer_id,
                workspace_id=workspace_a_id,
                member_user_id=owner_b_id,
            )
        assert await authz.remove_member(
            session,
            actor_user_id=user_a_id,
            workspace_id=workspace_a_id,
            member_user_id=viewer_id,
        )
        with pytest.raises(InsufficientWorkspaceRoleError):
            await authz.authorize(
                session,
                user_id=viewer_id,
                workspace_id=workspace_a_id,
            )


@pytest.mark.asyncio
async def test_workspace_invitation_is_email_bound_and_revocable(database: Database) -> None:
    authz = WorkspaceAuthorizationService()
    async with database.session_factory() as session:
        await _seed_roles(session)
        owner = User(email="invite-owner@example.com", display_name="Owner")
        invited_user = User(email="invited@example.com", display_name="Invited")
        wrong_user = User(email="wrong@example.com", display_name="Wrong")
        workspace = Workspace(name="Invitations", slug="invitations", owner=owner)
        session.add_all([owner, invited_user, wrong_user, workspace])
        await session.flush()
        owner_id = owner.id
        workspace_id = workspace.id
        await session.commit()

    async with database.session_factory() as session:
        issue = await authz.invite(
            session,
            actor_user_id=owner_id,
            workspace_id=workspace_id,
            email="invited@example.com",
            role_name=WorkspaceRole.RESEARCHER,
        )
        invitation_id = issue.invitation.id
        assert issue.invitation.token_hash != issue.token
        with pytest.raises(InvalidInvitationError):
            await authz.accept_invitation(
                session,
                user=wrong_user,
                token=issue.token,
            )
        accepted = await authz.accept_invitation(
            session,
            user=invited_user,
            token=issue.token,
        )
        assert accepted.user_id == invited_user.id
        authorized = await authz.authorize(
            session,
            user_id=invited_user.id,
            workspace_id=workspace_id,
        )
        assert authorized.role is WorkspaceRole.RESEARCHER
        with pytest.raises(InvalidInvitationError):
            await authz.accept_invitation(
                session,
                user=invited_user,
                token=issue.token,
            )

        revoked_issue = await authz.invite(
            session,
            actor_user_id=owner_id,
            workspace_id=workspace_id,
            email="wrong@example.com",
            role_name=WorkspaceRole.VIEWER,
        )
        assert await authz.revoke_invitation(
            session,
            actor_user_id=owner_id,
            workspace_id=workspace_id,
            invitation_id=revoked_issue.invitation.id,
        )
        with pytest.raises(InvalidInvitationError):
            await authz.accept_invitation(
                session,
                user=wrong_user,
                token=revoked_issue.token,
            )
        persisted_invitation = await session.get(WorkspaceInvitation, invitation_id)
        assert persisted_invitation is not None
        assert persisted_invitation.accepted_at is not None


def test_auth_api_cookies_redaction_and_csrf(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    database_path = tmp_path / "auth-api.db"
    database_url = f"sqlite+aiosqlite:///{database_path.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("AUTH_TOKEN_PEPPER", TOKEN_PEPPER)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    monkeypatch.setenv("FINRAG_WEB_ORIGIN", "http://localhost:3000")
    monkeypatch.setenv("FINRAG_ENV", "development")
    config = Config(str(API_DIRECTORY / "alembic.ini"))
    command.upgrade(config, "head")
    with sqlite3.connect(database_path) as connection:
        seeded_roles = {
            row[0] for row in connection.execute("SELECT name FROM roles WHERE is_system = 1")
        }
    assert seeded_roles == {"OWNER", "ADMIN", "RESEARCHER", "VIEWER"}

    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://unused:unused@localhost/unused")
    import finrag_api.main

    api = importlib.reload(finrag_api.main)
    test_database = Database(database_url)
    api.app.state.database = test_database
    api.app.state.authentication_service = AuthenticationService(TOKEN_PEPPER)
    client = TestClient(api.app)
    try:
        origin = {"Origin": "http://localhost:3000"}
        registration = client.post(
            "/api/v1/auth/register",
            headers=origin,
            json={
                "email": "api-auth@example.com",
                "display_name": "API Auth",
                "password": "api-test-password-12345",
            },
        )
        assert registration.status_code == 201, registration.text
        duplicate_registration = client.post(
            "/api/v1/auth/register",
            headers=origin,
            json={
                "email": "api-auth@example.com",
                "display_name": "API Auth",
                "password": "api-test-password-12345",
            },
        )
        assert duplicate_registration.status_code == registration.status_code
        assert duplicate_registration.json() == registration.json()
        login = client.post(
            "/api/v1/auth/login",
            headers=origin,
            json={
                "email": "api-auth@example.com",
                "password": "api-test-password-12345",
            },
        )
        assert login.status_code == 200
        assert "access_token" not in login.json()
        assert "refresh_token" not in login.json()
        assert "api-test-password-12345" not in login.text
        assert client.cookies.get("finrag_access")
        assert "httponly" in login.headers.get("set-cookie", "").lower()
        invalid_registration = client.post(
            "/api/v1/auth/register",
            headers=origin,
            json={
                "email": "another@example.com",
                "display_name": "Invalid",
                "password": "no-leak",
            },
        )
        assert invalid_registration.status_code == 422
        assert "no-leak" not in invalid_registration.text

        current = client.get("/api/v1/auth/me")
        assert current.status_code == 200
        csrf = client.get("/api/v1/auth/csrf")
        assert csrf.status_code == 200
        failed_csrf = client.post("/api/v1/auth/logout", headers=origin)
        assert failed_csrf.status_code == 403
        logout = client.post(
            "/api/v1/auth/logout",
            headers={
                **origin,
                "X-CSRF-Token": csrf.json()["csrf_token"],
            },
        )
        assert logout.status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 401
    finally:
        client.close()
        asyncio.run(test_database.dispose())
    assert "api-test-password-12345" not in caplog.text
