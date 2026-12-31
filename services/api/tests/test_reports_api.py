from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from finrag_api.api.v1.reports import (
    ReportCreateRequest,
    _authorize_workspace,
    _report_read,
    create_report,
    download_report,
)
from finrag_api.main import app
from finrag_core.agents.schemas import ResearchToolResult, ToolExecutionRecord
from finrag_core.authentication.service import AuthenticatedPrincipal, AuthenticationService
from finrag_core.authentication.workspaces import InsufficientWorkspaceRoleError
from finrag_core.documents.service import DocumentService
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import (
    Base,
    ChatMessage,
    ConversationSession,
    ResearchReport,
    ToolExecution,
    User,
    Workspace,
)
from finrag_core.persistence.reporting import ReportRepository
from finrag_core.reports.schemas import (
    ReportCreateOptions,
    ReportFormat,
    ReportType,
)
from finrag_core.retrieval.schemas import EvidenceCitation
from sqlalchemy import event, select
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.ext.asyncio import AsyncSession

USER_ID = UUID("00000000-0000-0000-0000-000000000001")
WORKSPACE_ID = UUID("00000000-0000-0000-0000-000000000002")
REPORT_ID = UUID("00000000-0000-0000-0000-000000000003")


@pytest_asyncio.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(f"sqlite+aiosqlite:///{(tmp_path / 'reports-api.db').as_posix()}")

    @event.listens_for(database.engine.sync_engine, "connect")
    def enable_foreign_keys(connection: DBAPIConnection, _: object) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield database
    await database.dispose()


def _report(workspace_id: UUID = WORKSPACE_ID) -> ResearchReport:
    now = datetime.now(UTC)
    key = f"workspaces/{workspace_id.hex}/reports/{REPORT_ID.hex}/1/{REPORT_ID.hex}.pdf"
    return ResearchReport(
        id=REPORT_ID,
        workspace_id=workspace_id,
        conversation_id=uuid4(),
        source_answer_message_id=uuid4(),
        source_tool_execution_ids=[],
        title="Annual report",
        report_type=ReportType.ANNUAL_PERFORMANCE.value,
        request_json={"formats": ["pdf"]},
        status="completed",
        attempt_count=1,
        available_at=now,
        artifact_metadata={
            "pdf": {
                "format": "pdf",
                "storage_key": key,
                "content_type": "application/pdf",
                "byte_size": 5,
                "checksum_sha256": "a" * 64,
                "attempt_count": 1,
            }
        },
        created_at=now,
        updated_at=now,
        generated_at=now,
    )


def test_report_routes_are_registered() -> None:
    paths = app.openapi()["paths"]
    prefix = "/api/v1/workspaces/{workspace_id}/reports"
    assert {"get", "post"} <= set(paths[prefix])
    assert "get" in paths[f"{prefix}/{{report_id}}"]
    assert "post" in paths[f"{prefix}/{{report_id}}/retry"]
    assert "get" in paths[f"{prefix}/{{report_id}}/download/{{report_format}}"]


def test_report_read_response_exposes_only_export_metadata() -> None:
    response = _report_read(_report())

    assert response.status == "completed"
    assert response.requested_formats == [ReportFormat.PDF]
    assert response.available_formats[0].format == ReportFormat.PDF
    assert response.available_formats[0].byte_size == 5
    assert "storage_key" not in response.model_dump_json()


@pytest.mark.asyncio
async def test_report_workspace_authorization_denies_nonmembers(monkeypatch) -> None:
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        "finrag_api.api.v1.reports.WorkspaceAuthorizationService.authorize",
        AsyncMock(side_effect=InsufficientWorkspaceRoleError()),
    )

    with pytest.raises(HTTPException) as error:
        await _authorize_workspace(
            cast(AsyncSession, object()),
            user_id=USER_ID,
            workspace_id=WORKSPACE_ID,
        )
    assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_create_report_rejects_conversation_outside_workspace(monkeypatch) -> None:
    monkeypatch.setattr(
        "finrag_api.api.v1.reports.require_authenticated_csrf",
        lambda *_: None,
    )
    monkeypatch.setattr(
        "finrag_api.api.v1.reports._authorize_workspace",
        lambda *_args, **_kwargs: _resolved_none(),
    )
    monkeypatch.setattr(
        "finrag_api.api.v1.reports.conversation_repository.get",
        _resolved_none,
    )
    principal = cast(
        AuthenticatedPrincipal,
        SimpleNamespace(user=SimpleNamespace(id=USER_ID)),
    )
    body = ReportCreateRequest(
        conversation_id=uuid4(),
        options=ReportCreateOptions(
            title="Annual report",
            report_type=ReportType.ANNUAL_PERFORMANCE,
            formats=[ReportFormat.PDF],
        ),
    )

    with pytest.raises(HTTPException) as error:
        await create_report(
            workspace_id=WORKSPACE_ID,
            body=body,
            request=cast(Request, object()),
            principal=principal,
            auth=cast(AuthenticationService, object()),
            session=cast(AsyncSession, object()),
        )
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_create_report_snapshots_only_the_completed_turn(
    database: Database,
    monkeypatch,
) -> None:
    now = datetime.now(UTC)
    citation = EvidenceCitation(
        document_id=uuid4(),
        document_version_id=uuid4(),
        document_title="Annual report",
        document_version=1,
        chunk_id=uuid4(),
        page_number=8,
        source_table_id=None,
        source_type="page_text",
        filename="annual.pdf",
        section="Results",
        content_hash="c" * 64,
    )
    record = ToolExecutionRecord(
        tool_call_id="call-1",
        tool_name="retrieve_evidence",
        status="succeeded",
        result=ResearchToolResult(
            status="succeeded",
            summary="Revenue details",
            data={},
            citations=[citation],
            verified_citations=[citation],
        ),
    )
    async with database.session_factory() as session:
        owner = User(email="report-owner@example.test", display_name="Owner")
        workspace = Workspace(name="Report workspace", slug="report-workspace", owner=owner)
        session.add_all([owner, workspace])
        await session.flush()
        conversation = ConversationSession(
            workspace_id=workspace.id,
            owner_user_id=owner.id,
            title="Revenue",
        )
        session.add(conversation)
        await session.flush()
        user_message = ChatMessage(
            workspace_id=workspace.id,
            conversation_session_id=conversation.id,
            role="user",
            content="How much revenue?",
            sequence_number=1,
            message_metadata={"research_message_kind": "user"},
            created_at=now,
            updated_at=now,
        )
        execution = ToolExecution(
            workspace_id=workspace.id,
            conversation_session_id=conversation.id,
            tool_name=record.tool_name,
            status="succeeded",
            arguments_json={},
            result_json=record.model_dump(mode="json"),
            created_at=now + timedelta(seconds=1),
            updated_at=now + timedelta(seconds=1),
        )
        answer_message = ChatMessage(
            workspace_id=workspace.id,
            conversation_session_id=conversation.id,
            role="assistant",
            content="Revenue was reported in the annual report.",
            sequence_number=3,
            message_metadata={"research_message_kind": "assistant_final"},
            created_at=now + timedelta(seconds=2),
            updated_at=now + timedelta(seconds=2),
        )
        later_answer = ChatMessage(
            workspace_id=workspace.id,
            conversation_session_id=conversation.id,
            role="assistant",
            content="A later answer.",
            sequence_number=5,
            message_metadata={"research_message_kind": "assistant_final"},
            created_at=now + timedelta(seconds=4),
            updated_at=now + timedelta(seconds=4),
        )
        later_execution = ToolExecution(
            workspace_id=workspace.id,
            conversation_session_id=conversation.id,
            tool_name=record.tool_name,
            status="succeeded",
            arguments_json={},
            result_json=record.model_dump(mode="json"),
            created_at=now + timedelta(milliseconds=3500),
            updated_at=now + timedelta(milliseconds=3500),
        )
        later_user = ChatMessage(
            workspace_id=workspace.id,
            conversation_session_id=conversation.id,
            role="user",
            content="Another question?",
            sequence_number=4,
            message_metadata={"research_message_kind": "user"},
            created_at=now + timedelta(seconds=3),
            updated_at=now + timedelta(seconds=3),
        )
        session.add_all(
            [user_message, execution, answer_message, later_user, later_execution, later_answer]
        )
        await session.commit()
        conversation_id = conversation.id
        workspace_id = workspace.id
        owner_id = owner.id
        answer_id = later_answer.id
        execution_id = later_execution.id

        principal = cast(
            AuthenticatedPrincipal,
            SimpleNamespace(user=SimpleNamespace(id=owner_id)),
        )
        monkeypatch.setattr(
            "finrag_api.api.v1.reports.require_authenticated_csrf",
            lambda *_: None,
        )

        async def authorized(*_: object, **__: object) -> None:
            return None

        async def get_conversation(*_: object, **__: object) -> ConversationSession:
            return conversation

        monkeypatch.setattr("finrag_api.api.v1.reports._authorize_workspace", authorized)
        monkeypatch.setattr(
            "finrag_api.api.v1.reports.conversation_repository.get",
            get_conversation,
        )
        response = await create_report(
            workspace_id=workspace_id,
            body=ReportCreateRequest(
                conversation_id=conversation_id,
                options=ReportCreateOptions(
                    title="Revenue report",
                    report_type=ReportType.ANNUAL_PERFORMANCE,
                    formats=[ReportFormat.PDF],
                ),
            ),
            request=cast(Request, object()),
            principal=principal,
            auth=cast(AuthenticationService, object()),
            session=session,
        )
        persisted = await session.scalar(
            select(ResearchReport).where(ResearchReport.id == response.id)
        )

    assert persisted is not None
    assert persisted.source_answer_message_id == answer_id
    assert persisted.source_tool_execution_ids == [str(execution_id)]


async def _resolved_none(*_: object, **__: object) -> None:
    return None


@pytest.mark.asyncio
async def test_download_uses_workspace_qualified_storage_key(monkeypatch) -> None:
    async def read_chunks(_: str) -> AsyncIterator[bytes]:
        yield b"PDF!!"

    async def authorized(*_: object, **__: object) -> None:
        return None

    async def get_report(
        *_: object,
        workspace_id: UUID,
        report_id: UUID,
    ) -> ResearchReport | None:
        assert workspace_id == WORKSPACE_ID
        assert report_id == REPORT_ID
        return _report(workspace_id)

    monkeypatch.setattr("finrag_api.api.v1.reports._authorize_workspace", authorized)
    monkeypatch.setattr(ReportRepository, "get", get_report)
    principal = cast(
        AuthenticatedPrincipal,
        SimpleNamespace(user=SimpleNamespace(id=USER_ID)),
    )
    response = await download_report(
        workspace_id=WORKSPACE_ID,
        report_id=REPORT_ID,
        report_format=ReportFormat.PDF,
        principal=principal,
        session=cast(AsyncSession, object()),
        documents=cast(
            DocumentService,
            SimpleNamespace(storage=SimpleNamespace(read_chunks=read_chunks)),
        ),
    )

    assert response.headers["cache-control"] == "private, no-store"
    assert isinstance(response, StreamingResponse)
    chunks: list[bytes] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk.encode() if isinstance(chunk, str) else bytes(chunk))
    assert b"".join(chunks) == b"PDF!!"
