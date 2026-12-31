import asyncio
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from finrag_core.persistence.credentials import (
    hash_mcp_access_credential,
    verify_mcp_access_credential,
)
from finrag_core.persistence.database import (
    Database,
    DatabaseUnavailableError,
    _database_connect_args,
)
from finrag_core.persistence.models import (
    Base,
    Document,
    DocumentVersion,
    MCPAccessCredential,
    MCPConnection,
    ModelProviderConfiguration,
    Role,
    User,
    Workspace,
    WorkspaceMembership,
)
from finrag_core.persistence.repositories import DocumentRepository
from finrag_core.persistence.schemas import (
    MCPAccessCredentialRead,
    ModelProviderConfigurationRead,
    UserRead,
)
from finrag_core.persistence.services import WorkspaceAccessService
from pydantic import SecretStr
from sqlalchemy import event, func, select
from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import selectinload
from sqlalchemy.schema import CreateTable

API_DIRECTORY = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("database_url", "expected"),
    [
        ("sqlite+aiosqlite:///local.db", {"timeout": 10}),
        ("postgresql+asyncpg://user:pass@localhost/finrag", {"timeout": 10}),
        ("postgresql+asyncpg://user:pass@127.0.0.1/finrag", {"timeout": 10}),
        ("postgresql+asyncpg://user:pass@[::1]/finrag", {"timeout": 10}),
        (
            "postgresql+asyncpg://user:pass@db.example/finrag",
            {"timeout": 10, "ssl": "verify-full"},
        ),
        (
            "postgresql+asyncpg://user:pass@db.example/finrag?sslmode=verify-full",
            {"timeout": 10},
        ),
    ],
)
def test_database_connection_requires_verified_tls_for_remote_postgres(
    database_url: str, expected: dict[str, object]
) -> None:
    assert _database_connect_args(database_url) == expected


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql+asyncpg:///finrag",
        "postgresql+asyncpg://user:pass@db.example/finrag?sslmode=require",
        "postgresql+asyncpg://user:pass@db.example/finrag?sslmode=verify-ca",
        "postgresql+asyncpg://user:pass@db.example/finrag?sslmode=disable",
    ],
)
def test_database_rejects_remote_postgres_without_full_certificate_validation(
    database_url: str,
) -> None:
    with pytest.raises(ValueError, match="host|sslmode=verify-full"):
        _database_connect_args(database_url)


@pytest_asyncio.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}")

    @event.listens_for(database.engine.sync_engine, "connect")
    def enable_foreign_keys(connection: DBAPIConnection, _: object) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield database
    await database.dispose()


@pytest.mark.asyncio
async def test_database_initialization_and_relationships(database: Database) -> None:
    await database.check_connection()

    async with database.transaction() as session:
        user = User(email="analyst@example.test", display_name="Analyst")
        workspace = Workspace(name="Research", slug="research", owner=user)
        role = Role(name="analyst")
        membership = WorkspaceMembership(user=user, role=role)
        workspace.memberships.append(membership)
        session.add_all([user, workspace, role])
        await session.flush()
        workspace_id = workspace.id

    async with database.session_factory() as session:
        statement = (
            select(Workspace)
            .where(Workspace.id == workspace_id)
            .options(
                selectinload(Workspace.memberships).selectinload(WorkspaceMembership.user),
                selectinload(Workspace.memberships).selectinload(WorkspaceMembership.role),
            )
        )
        loaded_workspace = await session.scalar(statement)
        assert loaded_workspace is not None
        assert loaded_workspace.memberships[0].user.email == "analyst@example.test"
        assert loaded_workspace.memberships[0].role.name == "analyst"


@pytest.mark.asyncio
async def test_database_configures_bounded_postgres_connection_pool() -> None:
    database = Database(
        "postgresql+asyncpg://user:pass@localhost/finrag",
        pool_size=7,
        max_overflow=3,
        pool_timeout_seconds=12,
        pool_recycle_seconds=900,
    )
    try:
        pool_size = getattr(database.engine.pool, "size", None)
        assert callable(pool_size)
        assert pool_size() == 7
    finally:
        await database.dispose()


@pytest.mark.asyncio
async def test_database_health_check_surfaces_connection_failure(tmp_path: Path) -> None:
    database = Database(f"sqlite+aiosqlite:///{(tmp_path / 'unavailable.db').as_posix()}")

    @event.listens_for(database.engine.sync_engine, "before_execute")
    def fail_health_query(*_: object, **__: object) -> None:
        raise OperationalError("SELECT 1", {}, OSError("database unavailable"))

    try:
        with pytest.raises(DatabaseUnavailableError, match="health check failed"):
            await database.check_connection()
    finally:
        await database.dispose()


@pytest.mark.asyncio
async def test_database_accepts_concurrent_independent_transactions(database: Database) -> None:
    async def insert_user(index: int) -> None:
        async with database.transaction() as session:
            session.add(User(email=f"parallel-{index}@example.test", display_name="Parallel"))

    await asyncio.gather(insert_user(1), insert_user(2))

    async with database.session_factory() as session:
        count = await session.scalar(select(func.count()).select_from(User))
    assert count == 2


@pytest.mark.asyncio
async def test_foreign_key_and_unique_constraints(database: Database) -> None:
    with pytest.raises(IntegrityError):
        async with database.transaction() as session:
            session.add(
                Workspace(
                    owner_user_id=uuid4(),
                    name="Invalid",
                    slug="invalid",
                )
            )
            await session.flush()

    with pytest.raises(IntegrityError):
        async with database.transaction() as session:
            owner = User(email="tenant@example.test", display_name="Tenant")
            workspace_id = uuid4()
            other_workspace_id = uuid4()
            workspace = Workspace(id=workspace_id, name="Tenant", slug="tenant", owner=owner)
            other_workspace = Workspace(
                id=other_workspace_id,
                name="Other",
                slug="other",
                owner=owner,
            )
            session.add_all([owner, workspace, other_workspace])
            await session.flush()
            document = Document(
                workspace_id=workspace_id,
                original_filename="tenant.pdf",
                storage_key="tenant/tenant.pdf",
                media_type="application/pdf",
            )
            session.add(document)
            await session.flush()
            session.add(
                DocumentVersion(
                    workspace_id=other_workspace_id,
                    document_id=document.id,
                    version_number=1,
                    content_hash="0" * 64,
                    byte_size=0,
                )
            )
            await session.flush()

    with pytest.raises(IntegrityError):
        async with database.transaction() as session:
            session.add_all(
                [
                    User(email="same@example.test", display_name="First"),
                    User(email="same@example.test", display_name="Second"),
                ]
            )
            await session.flush()


@pytest.mark.asyncio
async def test_transaction_rolls_back_on_failure(database: Database) -> None:
    with pytest.raises(RuntimeError, match="abort"):
        async with database.transaction() as session:
            session.add(User(email="rollback@example.test", display_name="Rollback"))
            await session.flush()
            raise RuntimeError("abort")

    async with database.session_factory() as session:
        user_count = await session.scalar(select(func.count()).select_from(User))
        assert user_count == 0


@pytest.mark.asyncio
async def test_workspace_access_and_document_repository_are_isolated(
    database: Database,
) -> None:
    repository = DocumentRepository()
    access_service = WorkspaceAccessService()

    async with database.transaction() as session:
        owner = User(email="owner@example.test", display_name="Owner")
        stranger = User(email="stranger@example.test", display_name="Stranger")
        owner_workspace = Workspace(id=uuid4(), name="Owner", slug="owner", owner=owner)
        session.add_all([owner, stranger, owner_workspace])
        await session.flush()
        document = Document(
            workspace_id=owner_workspace.id,
            original_filename="report.pdf",
            storage_key="owner/report.pdf",
            media_type="application/pdf",
        )
        session.add(document)
        await session.flush()
        owner_id = owner.id
        stranger_id = stranger.id
        owner_workspace_id = owner_workspace.id
        document_id = document.id

    async with database.session_factory() as session:
        assert (
            await access_service.get_accessible_workspace(session, owner_workspace_id, owner_id)
        ) is not None
        assert (
            await access_service.get_accessible_workspace(session, owner_workspace_id, uuid4())
        ) is None
        assert (
            await repository.get(session, owner_workspace_id, owner_id, document_id)
        ) is not None
        assert (await repository.get(session, owner_workspace_id, stranger_id, document_id)) is None
        assert await repository.list_for_workspace(session, owner_workspace_id, stranger_id) == []
        owner_user = await session.get(User, owner_id)
        assert owner_user is not None
        owner_user.is_active = False
        await session.flush()
        assert (
            await access_service.get_accessible_workspace(session, owner_workspace_id, owner_id)
        ) is None


def test_alembic_upgrade_and_downgrade_are_reversible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_path = tmp_path / "migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database_path.as_posix()}")
    config = Config(str(API_DIRECTORY / "alembic.ini"))

    command.upgrade(config, "head")
    command.check(config)
    with sqlite3.connect(database_path) as connection:
        upgraded_tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert "users" in upgraded_tables
    assert "document_chunks" in upgraded_tables
    assert "financial_observations" in upgraded_tables
    document_version_columns = {
        row[1] for row in connection.execute("PRAGMA table_info(document_versions)")
    }
    assert "idempotency_key_hash" in document_version_columns
    processing_job_columns = {
        row[1] for row in connection.execute("PRAGMA table_info(document_processing_jobs)")
    }
    assert {"available_at", "dead_lettered_at"}.issubset(processing_job_columns)
    processing_job_indexes = {
        row[1] for row in connection.execute("PRAGMA index_list(document_processing_jobs)")
    }
    assert "ix_document_jobs_status_available" in processing_job_indexes
    document_schema = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='documents'"
    ).fetchone()
    assert document_schema is not None
    assert "ck_documents_status" in document_schema[0]

    command.downgrade(config, "base")
    with sqlite3.connect(database_path) as connection:
        remaining_tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert remaining_tables == {"alembic_version"}


def test_schema_compiles_for_postgresql_dialect() -> None:
    statements = [
        str(CreateTable(table).compile(dialect=dialect())) for table in Base.metadata.sorted_tables
    ]

    assert len(statements) == len(Base.metadata.tables)
    assert "JSONB" in str(
        CreateTable(Base.metadata.tables["workspaces"]).compile(dialect=dialect())
    )


def test_public_schemas_exclude_secret_material() -> None:
    user = UserRead.model_validate(
        {
            "id": uuid4(),
            "email": "safe@example.test",
            "display_name": "Safe",
            "is_active": True,
            "password_hash": "must-not-leak",
        }
    )
    credential = MCPAccessCredentialRead.model_validate(
        {
            "id": uuid4(),
            "connection_id": uuid4(),
            "label": "local",
            "credential_hash": "must-not-leak",
        }
    )
    provider = ModelProviderConfigurationRead.model_validate(
        {
            "id": uuid4(),
            "provider_name": "nvidia",
            "configuration_name": "primary",
            "model_name": "test",
            "base_url": None,
            "secret_reference": "must-not-leak",
        }
    )

    assert "password_hash" not in user.model_dump()
    assert "credential_hash" not in credential.model_dump()
    assert "secret_reference" not in provider.model_dump()

    with pytest.raises(ValueError, match="secret references"):
        ModelProviderConfiguration(
            workspace_id=uuid4(),
            provider_name="nvidia",
            configuration_name="primary",
            model_name="test",
            settings_json={"nested": [{"nvidia_api_key": "raw-secret"}]},
        )
    with pytest.raises(ValueError, match="secret references"):
        MCPConnection(
            workspace_id=uuid4(),
            name="remote",
            transport="streamable_http",
            configuration_json={"headers": [{"Authorization": "Bearer raw-secret"}]},
        )
    with pytest.raises(ValueError, match="secret_reference"):
        ModelProviderConfiguration(
            workspace_id=uuid4(),
            provider_name="nvidia",
            configuration_name="primary",
            model_name="test",
            secret_reference="raw-api-key",
        )
    with pytest.raises(ValueError, match="credentials"):
        ModelProviderConfiguration(
            workspace_id=uuid4(),
            provider_name="nvidia",
            configuration_name="primary",
            model_name="test",
            base_url="https://user:password@provider.example/v1",
        )
    with pytest.raises(ValueError, match="SHA-256"):
        MCPAccessCredential(
            workspace_id=uuid4(),
            connection_id=uuid4(),
            credential_hash="plaintext-secret",
            label="invalid",
        )
    with pytest.raises(ValueError, match="credentials"):
        MCPConnection(
            workspace_id=uuid4(),
            name="remote",
            transport="streamable_http",
            endpoint="https://mcp.example/server?api_key=plaintext-secret",
        )


def test_mcp_credential_hashing_and_verification() -> None:
    credential = SecretStr("generated-mcp-token-that-is-at-least-32-chars")
    digest = hash_mcp_access_credential(credential)
    stored_credential = MCPAccessCredential(
        workspace_id=uuid4(),
        connection_id=uuid4(),
        credential_hash=digest,
        label="test token",
    )

    assert len(digest) == 64
    assert digest != credential.get_secret_value()
    assert stored_credential.credential_hash == digest
    assert verify_mcp_access_credential(credential, digest)
    assert not verify_mcp_access_credential(
        SecretStr("a-different-generated-token-with-entropy"), digest
    )
    with pytest.raises(ValueError, match="32 characters"):
        hash_mcp_access_credential(SecretStr("short"))
