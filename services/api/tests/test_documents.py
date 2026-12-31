import asyncio
import hashlib
import io
import zipfile
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import BinaryIO, cast
from uuid import UUID

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from finrag_api.core.config import Settings
from finrag_api.core.middleware import DocumentUploadBodyLimitMiddleware
from finrag_core.authentication.schemas import WorkspaceRole
from finrag_core.authentication.service import AuthenticationService, SessionCredentials
from finrag_core.documents.errors import (
    DocumentAccessDeniedError,
    DocumentIntegrityError,
    DocumentStorageError,
    DocumentTooLargeError,
    DuplicateDocumentError,
    IdempotencyConflictError,
    InvalidDocumentUploadError,
    UnsupportedDocumentTypeError,
    WorkspaceStorageQuotaExceededError,
)
from finrag_core.documents.jobs import DocumentJobLifecycle
from finrag_core.documents.service import DocumentService
from finrag_core.documents.status import (
    DocumentStatus,
    ProcessingFailureCode,
    ProcessingJobStatus,
)
from finrag_core.documents.storage import (
    LocalDocumentStorage,
    R2DocumentStorage,
    StoredObject,
    make_workspace_storage_key,
)
from finrag_core.documents.validation import DocumentFormat, validate_document_file
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import (
    Base,
    Document,
    Role,
    User,
    Workspace,
    WorkspaceMembership,
)
from pydantic import SecretStr, ValidationError
from sqlalchemy import event, select
from sqlalchemy.engine.interfaces import DBAPIConnection
from starlette.types import Message, Receive, Scope, Send

TOKEN_PEPPER = "document-test-token-pepper-is-long-enough"
PDF_CONTENT = b"%PDF-1.7\nresearch evidence\n%%EOF"


@pytest_asyncio.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(f"sqlite+aiosqlite:///{(tmp_path / 'documents.db').as_posix()}")

    @event.listens_for(database.engine.sync_engine, "connect")
    def enable_foreign_keys(connection: DBAPIConnection, _: object) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield database
    await database.dispose()


def _ooxml_bytes(extension: str, *, unsafe_path: bool = False) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        if extension == ".docx":
            archive.writestr("word/document.xml", "<document/>")
        else:
            archive.writestr("xl/workbook.xml", "<workbook/>")
        if unsafe_path:
            archive.writestr("../outside.txt", "unsafe")
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("filename", "content", "media_type", "expected_format"),
    [
        ("report.pdf", PDF_CONTENT, "application/pdf", DocumentFormat.PDF),
        ("metrics.csv", b"name,value\nRevenue,42\n", "text/csv", DocumentFormat.CSV),
        (
            "tables.xlsx",
            _ooxml_bytes(".xlsx"),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            DocumentFormat.XLSX,
        ),
        (
            "memo.docx",
            _ooxml_bytes(".docx"),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            DocumentFormat.DOCX,
        ),
        ("notes.txt", b"Financial evidence\n", "text/plain", DocumentFormat.TXT),
        ("notes.md", b"# Financial evidence\n", "text/markdown", DocumentFormat.MARKDOWN),
    ],
)
def test_validate_supported_document_formats(
    filename: str,
    content: bytes,
    media_type: str,
    expected_format: DocumentFormat,
) -> None:
    validated = validate_document_file(
        io.BytesIO(content),
        filename=filename,
        declared_media_type=media_type,
        max_file_size=1024 * 1024,
    )
    assert validated.format is expected_format
    assert validated.byte_size == len(content)
    assert validated.checksum_sha256 == hashlib.sha256(content).hexdigest()


def test_validation_rejects_spoofed_oversized_and_unsafe_documents() -> None:
    with pytest.raises(UnsupportedDocumentTypeError):
        validate_document_file(
            io.BytesIO(PDF_CONTENT),
            filename="report.pdf",
            declared_media_type="text/plain",
            max_file_size=1024,
        )
    with pytest.raises(DocumentTooLargeError):
        validate_document_file(
            io.BytesIO(PDF_CONTENT),
            filename="report.pdf",
            declared_media_type="application/pdf",
            max_file_size=8,
        )
    with pytest.raises(InvalidDocumentUploadError):
        validate_document_file(
            io.BytesIO(_ooxml_bytes(".docx", unsafe_path=True)),
            filename="memo.docx",
            declared_media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            max_file_size=1024 * 1024,
        )
    sanitized = validate_document_file(
        io.BytesIO(PDF_CONTENT),
        filename="..\\private.pdf",
        declared_media_type="application/pdf",
        max_file_size=1024,
    )
    assert sanitized.filename == "private.pdf"


@pytest.mark.asyncio
async def test_upload_middleware_limits_chunked_request_bodies() -> None:
    app_called = False
    response_statuses: list[int] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        nonlocal app_called
        app_called = True
        await receive()

    async def receive() -> Message:
        return {"type": "http.request", "body": b"larger-than-limit", "more_body": False}

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            response_statuses.append(message["status"])

    middleware = DocumentUploadBodyLimitMiddleware(app, max_body_bytes=8)
    scope = cast(
        Scope,
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/workspaces/00000000-0000-0000-0000-000000000001/documents",
            "headers": [],
        },
    )
    await middleware(scope, receive, send)
    assert app_called
    assert response_statuses == [413]


@pytest.mark.asyncio
async def test_storage_checksum_mismatch_cleans_up_staged_object(
    database: Database,
    tmp_path: Path,
) -> None:
    user_id, workspace_id = await _create_owner_workspace(database)

    class MismatchedChecksumStorage(LocalDocumentStorage):
        async def put(self, key: str, chunks: AsyncIterator[bytes]) -> StoredObject:
            stored = await super().put(key, chunks)
            return StoredObject(stored.byte_size, "0" * 64)

    storage = MismatchedChecksumStorage(tmp_path / "mismatched")
    service = DocumentService(
        storage,
        max_file_size_bytes=1024,
        workspace_quota_bytes=1024,
        retention_days=2,
    )
    async with database.session_factory() as session:
        with pytest.raises(DocumentIntegrityError):
            await service.upload(
                session,
                workspace_id=workspace_id,
                user_id=user_id,
                source=io.BytesIO(PDF_CONTENT),
                filename="mismatch.pdf",
                declared_media_type="application/pdf",
            )
        assert await session.scalar(select(Document.id)) is None
    assert not any(path.is_file() for path in (tmp_path / "mismatched").rglob("*"))


async def _byte_chunks(content: bytes) -> AsyncIterator[bytes]:
    yield content


@pytest.mark.asyncio
async def test_local_storage_checks_keys_and_verifies_bytes(tmp_path: Path) -> None:
    storage = LocalDocumentStorage(tmp_path / "private-documents")
    key = "a" * 32
    stored = await storage.put(key, _byte_chunks(PDF_CONTENT))
    assert stored == StoredObject(
        byte_size=len(PDF_CONTENT),
        checksum_sha256=hashlib.sha256(PDF_CONTENT).hexdigest(),
    )
    chunks = [chunk async for chunk in storage.read_chunks(key)]
    assert b"".join(chunks) == PDF_CONTENT
    with pytest.raises(DocumentStorageError, match="Invalid internal storage key"):
        await storage.delete("../outside")
    await storage.delete(key)
    assert not (tmp_path / "private-documents" / key).exists()

    workspace_id = UUID("a162e508-dcc1-4d54-a850-2b276257e84c")
    object_id = UUID("be94057b-d3a6-438e-8494-4e8d2b69a623")
    scoped_key = make_workspace_storage_key(workspace_id, object_id)
    await storage.put(scoped_key, _byte_chunks(PDF_CONTENT))
    scoped_chunks = [chunk async for chunk in storage.read_chunks(scoped_key)]
    assert b"".join(scoped_chunks) == PDF_CONTENT
    assert (
        tmp_path
        / "private-documents"
        / "workspaces"
        / workspace_id.hex
        / "documents"
        / object_id.hex
    ).is_file()
    await storage.delete(scoped_key)


class _FakeR2Body:
    def __init__(self, content: bytes) -> None:
        self._source = io.BytesIO(content)

    def read(self, amount: int) -> bytes:
        return self._source.read(amount)

    def close(self) -> None:
        self._source.close()


class _FakeR2Client:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.metadata: dict[tuple[str, str], str] = {}
        self.checked_bucket: str | None = None
        self.corrupt_metadata = False

    def head_bucket(self, *, Bucket: str) -> None:
        self.checked_bucket = Bucket

    def upload_fileobj(
        self, Fileobj: BinaryIO, Bucket: str, Key: str, *, ExtraArgs: dict[str, dict[str, str]]
    ) -> None:
        self.objects[(Bucket, Key)] = Fileobj.read()
        self.metadata[(Bucket, Key)] = ExtraArgs["Metadata"]["sha256"]

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, object]:
        content = self.objects[(Bucket, Key)]
        return {
            "ContentLength": len(content),
            "Metadata": {
                "sha256": ("0" * 64 if self.corrupt_metadata else self.metadata[(Bucket, Key)])
            },
        }

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, _FakeR2Body]:
        return {"Body": _FakeR2Body(self.objects[(Bucket, Key)])}

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        self.objects.pop((Bucket, Key), None)
        self.metadata.pop((Bucket, Key), None)

    def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_r2_storage_uses_tenant_scoped_keys_and_verifies_upload_bytes() -> None:
    client = _FakeR2Client()
    storage = R2DocumentStorage(
        account_id="test-account",
        bucket_name="finrag-documents",
        access_key_id=SecretStr("test-access-key"),
        secret_access_key=SecretStr("test-secret-key"),
        client=client,
    )
    workspace_id = UUID("a162e508-dcc1-4d54-a850-2b276257e84c")
    object_id = UUID("be94057b-d3a6-438e-8494-4e8d2b69a623")
    key = make_workspace_storage_key(workspace_id, object_id)

    await storage.check_connection()
    stored = await storage.put(key, _byte_chunks(PDF_CONTENT))
    chunks = [chunk async for chunk in storage.read_chunks(key)]

    assert client.checked_bucket == "finrag-documents"
    assert stored == StoredObject(len(PDF_CONTENT), hashlib.sha256(PDF_CONTENT).hexdigest())
    assert b"".join(chunks) == PDF_CONTENT
    assert set(client.objects) == {("finrag-documents", key)}
    await storage.delete(key)
    assert client.objects == {}
    with pytest.raises(DocumentStorageError, match="Invalid internal storage key"):
        await storage.delete("../other-tenant/object")
    await storage.aclose()

    corrupt_client = _FakeR2Client()
    corrupt_client.corrupt_metadata = True
    corrupt_storage = R2DocumentStorage(
        account_id="test-account",
        bucket_name="finrag-documents",
        access_key_id=SecretStr("test-access-key"),
        secret_access_key=SecretStr("test-secret-key"),
        client=corrupt_client,
    )
    with pytest.raises(DocumentStorageError, match="checksum verification failed"):
        await corrupt_storage.put(key, _byte_chunks(PDF_CONTENT))
    assert corrupt_client.objects == {}
    await corrupt_storage.aclose()


def test_r2_backend_requires_all_server_side_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FINRAG_DOCUMENT_STORAGE_BACKEND", "r2")
    for name in ("R2_ACCOUNT_ID", "R2_BUCKET_NAME", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "")
    with pytest.raises(ValidationError, match="R2_ACCOUNT_ID"):
        Settings()


async def _create_owner_workspace(database: Database) -> tuple[UUID, UUID]:
    async with database.session_factory() as session:
        owner = User(email="owner@documents.test", display_name="Owner")
        workspace = Workspace(name="Documents", slug="documents", owner=owner)
        session.add_all([owner, workspace])
        await session.flush()
        result = owner.id, workspace.id
        await session.commit()
        return result


@pytest.mark.asyncio
async def test_upload_tenant_isolation_idempotency_jobs_and_retention(
    database: Database,
    tmp_path: Path,
) -> None:
    user_id, workspace_id = await _create_owner_workspace(database)
    outsider_id = UUID(int=1)
    storage = LocalDocumentStorage(tmp_path / "documents")
    service = DocumentService(
        storage,
        max_file_size_bytes=1024,
        workspace_quota_bytes=len(PDF_CONTENT),
        retention_days=2,
    )
    async with database.session_factory() as session:
        with pytest.raises(DocumentAccessDeniedError):
            await service.list_documents(
                session,
                workspace_id=workspace_id,
                user_id=outsider_id,
            )

        upload = await service.upload(
            session,
            workspace_id=workspace_id,
            user_id=user_id,
            source=io.BytesIO(PDF_CONTENT),
            filename="evidence.pdf",
            declared_media_type="application/pdf",
            idempotency_key="upload-request-0001",
        )
        assert upload.created
        assert upload.document.id is not None
        assert upload.document.current_version_id is not None
        stored_document = await session.get(Document, upload.document.id)
        assert stored_document is not None
        assert f"workspaces/{workspace_id.hex}/documents/" in stored_document.storage_key
        assert upload.document.status is DocumentStatus.QUEUED
        assert upload.document.processing_job_status is ProcessingJobStatus.QUEUED
        download = await service.download(
            session,
            workspace_id=workspace_id,
            user_id=user_id,
            document_id=upload.document.id,
        )
        assert b"".join([chunk async for chunk in download.chunks]) == PDF_CONTENT
        with pytest.raises(DocumentAccessDeniedError):
            await service.download(
                session,
                workspace_id=workspace_id,
                user_id=outsider_id,
                document_id=upload.document.id,
            )
        await storage.delete(stored_document.storage_key)
        with pytest.raises(DocumentStorageError):
            await service.download(
                session,
                workspace_id=workspace_id,
                user_id=user_id,
                document_id=upload.document.id,
            )

        replay = await service.upload(
            session,
            workspace_id=workspace_id,
            user_id=user_id,
            source=io.BytesIO(PDF_CONTENT),
            filename="evidence.pdf",
            declared_media_type="application/pdf",
            idempotency_key="upload-request-0001",
        )
        assert not replay.created
        assert replay.document.id == upload.document.id

        with pytest.raises(IdempotencyConflictError):
            await service.upload(
                session,
                workspace_id=workspace_id,
                user_id=user_id,
                source=io.BytesIO(b"%PDF-1.7\nother data\n%%EOF"),
                filename="other.pdf",
                declared_media_type="application/pdf",
                idempotency_key="upload-request-0001",
            )
        with pytest.raises(DuplicateDocumentError):
            await service.upload(
                session,
                workspace_id=workspace_id,
                user_id=user_id,
                source=io.BytesIO(PDF_CONTENT),
                filename="evidence.pdf",
                declared_media_type="application/pdf",
                idempotency_key="upload-request-0002",
            )
        with pytest.raises(WorkspaceStorageQuotaExceededError):
            await service.upload(
                session,
                workspace_id=workspace_id,
                user_id=user_id,
                source=io.BytesIO(b"%PDF-1.7\n" + b"x" * 50 + b"\n%%EOF"),
                filename="large.pdf",
                declared_media_type="application/pdf",
                idempotency_key="upload-request-0003",
            )

        lifecycle = DocumentJobLifecycle()
        job_id = upload.document.processing_job_id
        assert job_id is not None
        await lifecycle.start(session, job_id)
        await lifecycle.mark_failed(session, job_id, ProcessingFailureCode.PROCESSING_FAILED)
        failed = await service.get_document(
            session,
            workspace_id=workspace_id,
            user_id=user_id,
            document_id=upload.document.id,
        )
        assert failed.status is DocumentStatus.FAILED
        assert failed.failure_reason == ProcessingFailureCode.PROCESSING_FAILED.value

        retried = await service.retry(
            session,
            workspace_id=workspace_id,
            user_id=user_id,
            document_id=upload.document.id,
        )
        assert retried.status is DocumentStatus.QUEUED
        await lifecycle.start(session, job_id)
        await lifecycle.mark_indexing(session, job_id)
        await lifecycle.mark_ready(session, job_id)
        ready = await service.get_document(
            session,
            workspace_id=workspace_id,
            user_id=user_id,
            document_id=upload.document.id,
        )
        assert ready.status is DocumentStatus.READY
        assert ready.processing_job_status is ProcessingJobStatus.SUCCEEDED

        deleted = await service.delete(
            session,
            workspace_id=workspace_id,
            user_id=user_id,
            document_id=upload.document.id,
        )
        assert deleted.retention_until == deleted.deleted_at + timedelta(days=2)
        assert (
            await service.purge_expired_documents(
                session,
                now=deleted.retention_until + timedelta(seconds=1),
            )
            == 1
        )
        assert await session.get(Document, upload.document.id) is None
        version_id = upload.document.current_version_id
        assert version_id is not None
        assert not (tmp_path / "documents" / version_id.hex).exists()
        assert not (
            tmp_path / "documents" / "workspaces" / workspace_id.hex / "documents" / version_id.hex
        ).exists()


def test_document_api_requires_workspace_access_and_csrf(
    database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from finrag_api.main import app

    monkeypatch.setenv("FINRAG_WEB_ORIGIN", "http://localhost:3000")
    auth = AuthenticationService(TOKEN_PEPPER)

    async def setup_api() -> tuple[UUID, SessionCredentials]:
        async with database.session_factory() as session:
            assert await auth.register(
                session,
                email="api-document-owner@example.test",
                display_name="API Owner",
                password="a-document-test-password-123",
            )
            owner = await session.scalar(
                select(User).where(User.email == "api-document-owner@example.test")
            )
            assert owner is not None
            workspace = Workspace(name="API workspace", slug="api-workspace", owner=owner)
            session.add(workspace)
            await session.commit()
            workspace_id = workspace.id
            _, credentials = await auth.login(
                session,
                email=owner.email,
                password="a-document-test-password-123",
                remote_ip="127.0.0.1",
            )
            return workspace_id, credentials

    workspace_id, credentials = asyncio.run(setup_api())
    app.state.database = database
    app.state.authentication_service = auth
    app.state.document_service = DocumentService(
        LocalDocumentStorage(tmp_path / "api-documents"),
        max_file_size_bytes=1024,
        workspace_quota_bytes=1024,
        retention_days=30,
    )
    headers = {
        "Origin": "http://localhost:3000",
        "X-CSRF-Token": credentials.csrf_token,
        "Cookie": (
            f"finrag_access={credentials.access_token}; finrag_csrf={credentials.csrf_token}"
        ),
    }

    client = TestClient(app)
    try:
        upload = client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers=headers,
            files={"file": ("report.pdf", PDF_CONTENT, "application/pdf")},
            data={},
        )
        assert upload.status_code == 201, upload.text
        assert upload.json()["document"]["status"] == DocumentStatus.QUEUED.value
        assert credentials.access_token not in upload.text
        assert credentials.csrf_token not in upload.text
        document_id = upload.json()["document"]["id"]
        document_path = f"/api/v1/workspaces/{workspace_id}/documents/{document_id}"
        assert (
            client.get(
                f"/api/v1/workspaces/{workspace_id}/documents",
                headers=headers,
            ).json()["total"]
            == 1
        )
        assert client.get(document_path, headers=headers).status_code == 200
        downloaded = client.get(f"{document_path}/download", headers=headers)
        assert downloaded.status_code == 200
        assert downloaded.content == PDF_CONTENT
        assert downloaded.headers["content-disposition"].endswith("report.pdf")
        assert downloaded.headers["cache-control"] == "private, no-store"
        assert client.get(f"{document_path}/status", headers=headers).json()["status"] == "QUEUED"
        assert (
            client.get(f"{document_path}/versions", headers=headers).json()["items"][0][
                "version_number"
            ]
            == 1
        )

        missing_csrf = dict(headers)
        missing_csrf.pop("X-CSRF-Token")
        denied = client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers=missing_csrf,
            files={"file": ("report.pdf", PDF_CONTENT, "application/pdf")},
        )
        assert denied.status_code == 403

        async def create_viewer() -> SessionCredentials:
            async with database.session_factory() as session:
                assert await auth.register(
                    session,
                    email="api-document-viewer@example.test",
                    display_name="API Viewer",
                    password="a-document-viewer-password-123",
                )
                viewer = await session.scalar(
                    select(User).where(User.email == "api-document-viewer@example.test")
                )
                assert viewer is not None
                role = Role(name=WorkspaceRole.VIEWER.value, is_system=True)
                session.add(role)
                await session.flush()
                session.add(
                    WorkspaceMembership(
                        workspace_id=workspace_id,
                        user_id=viewer.id,
                        role_id=role.id,
                    )
                )
                await session.commit()
                _, viewer_credentials = await auth.login(
                    session,
                    email=viewer.email,
                    password="a-document-viewer-password-123",
                    remote_ip="127.0.0.3",
                )
                return viewer_credentials

        viewer_credentials = asyncio.run(create_viewer())
        viewer_headers = {
            "Origin": "http://localhost:3000",
            "X-CSRF-Token": viewer_credentials.csrf_token,
            "Cookie": (
                f"finrag_access={viewer_credentials.access_token}; "
                f"finrag_csrf={viewer_credentials.csrf_token}"
            ),
        }
        viewer_upload = client.post(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers=viewer_headers,
            files={"file": ("viewer.pdf", PDF_CONTENT, "application/pdf")},
        )
        assert viewer_upload.status_code == 403

        deleted = client.delete(document_path, headers=headers)
        assert deleted.status_code == 200, deleted.text
        assert client.get(document_path, headers=headers).status_code == 404

        outsider_id = asyncio.run(_register_api_outsider(database, auth))

        async def login_outsider():
            async with database.session_factory() as session:
                outsider = await session.get(User, outsider_id)
                assert outsider is not None
                return await auth.login(
                    session,
                    email=outsider.email,
                    password="a-document-outsider-password-123",
                    remote_ip="127.0.0.2",
                )

        _, outsider_credentials = asyncio.run(login_outsider())
        outsider_headers = {
            "Cookie": f"finrag_access={outsider_credentials.access_token}",
        }
        inaccessible = client.get(
            f"/api/v1/workspaces/{workspace_id}/documents",
            headers=outsider_headers,
        )
        assert inaccessible.status_code == 403
    finally:
        client.close()
        app.state.database = None
        app.state.authentication_service = None
        app.state.document_service = None


async def _register_api_outsider(database: Database, auth: AuthenticationService) -> UUID:
    async with database.session_factory() as session:
        assert await auth.register(
            session,
            email="api-document-outsider@example.test",
            display_name="API Outsider",
            password="a-document-outsider-password-123",
        )
        user = await session.scalar(
            select(User).where(User.email == "api-document-outsider@example.test")
        )
        assert user is not None
        return user.id
