from collections.abc import AsyncIterator
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from finrag_core.agents.schemas import ResearchToolResult, ToolExecutionRecord
from finrag_core.documents.storage import LocalDocumentStorage
from finrag_core.persistence.base import utc_now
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
from finrag_core.reports.schemas import ReportCreateOptions, ReportFormat, ReportType
from finrag_core.retrieval.schemas import EvidenceCitation
from finrag_worker.jobs.report_generation import (
    ReportGenerationFailure,
    ReportGenerationWorker,
)
from pypdf import PdfReader
from sqlalchemy import event, select
from sqlalchemy.engine.interfaces import DBAPIConnection


@pytest_asyncio.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(f"sqlite+aiosqlite:///{(tmp_path / 'reports.db').as_posix()}")

    @event.listens_for(database.engine.sync_engine, "connect")
    def enable_foreign_keys(connection: DBAPIConnection, _: object) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield database
    await database.dispose()


def _citation() -> EvidenceCitation:
    return EvidenceCitation(
        document_id=uuid4(),
        document_version_id=uuid4(),
        document_title="Synthetic annual report",
        document_version=1,
        chunk_id=uuid4(),
        page_number=4,
        source_table_id=None,
        source_type="page_text",
        filename="synthetic-report.pdf",
        section="Financial results",
        content_hash="b" * 64,
    )


def _tool_record() -> ToolExecutionRecord:
    citation = _citation()
    return ToolExecutionRecord(
        tool_call_id="call-1",
        tool_name="retrieve_evidence",
        status="succeeded",
        result=ResearchToolResult(
            status="succeeded",
            summary="Revenue was reported in USD millions.",
            data={
                "evidence": [
                    {
                        "citation": citation.model_dump(mode="json"),
                        "text": "Revenue was USD 100 million for FY2025.",
                    }
                ]
            },
            citations=[citation],
            verified_citations=[citation],
        ),
    )


async def _create_job(
    database: Database,
    *,
    with_evidence: bool,
) -> tuple[UUID, UUID, UUID]:
    repository = ReportRepository()
    async with database.session_factory() as session:
        owner = User(email=f"{uuid4().hex}@report.test", display_name="Researcher")
        workspace = Workspace(name="Report workspace", slug=f"report-{uuid4().hex}", owner=owner)
        session.add_all([owner, workspace])
        await session.flush()
        conversation = ConversationSession(
            workspace_id=workspace.id,
            owner_user_id=owner.id,
            title="Annual revenue research",
        )
        session.add(conversation)
        await session.flush()
        session.add(
            ChatMessage(
                workspace_id=workspace.id,
                conversation_session_id=conversation.id,
                role="assistant",
                content="Revenue was USD 100 million for FY2025.",
                sequence_number=1,
                message_metadata={"research_message_kind": "assistant_final"},
            )
        )
        await session.flush()
        answer_message_id = await session.scalar(
            select(ChatMessage.id).where(
                ChatMessage.workspace_id == workspace.id,
                ChatMessage.conversation_session_id == conversation.id,
                ChatMessage.role == "assistant",
            )
        )
        assert answer_message_id is not None
        execution_ids: list[UUID] = []
        if with_evidence:
            record = _tool_record()
            execution = ToolExecution(
                workspace_id=workspace.id,
                conversation_session_id=conversation.id,
                tool_name=record.tool_name,
                status="succeeded",
                arguments_json=record.arguments,
                result_json=record.model_dump(mode="json"),
            )
            session.add(execution)
            await session.flush()
            execution_ids.append(execution.id)
        report = await repository.create(
            session,
            workspace_id=workspace.id,
            conversation_id=conversation.id,
            source_answer_message_id=answer_message_id,
            source_tool_execution_ids=execution_ids,
            user_id=owner.id,
            options=ReportCreateOptions(
                title="Annual financial performance",
                report_type=ReportType.ANNUAL_PERFORMANCE,
                formats=[ReportFormat.PDF, ReportFormat.DOCX, ReportFormat.XLSX],
            ),
        )
        return report.id, workspace.id, conversation.id


@pytest.mark.asyncio
async def test_worker_generates_private_formats_from_verified_conversation(
    database: Database,
    tmp_path: Path,
) -> None:
    report_id, workspace_id, _ = await _create_job(database, with_evidence=True)
    storage = LocalDocumentStorage(tmp_path / "private-report-exports")
    worker = ReportGenerationWorker(database, storage)
    async with database.session_factory() as session:
        report = await session.get(ResearchReport, report_id)
        assert report is not None
        session.add(
            ChatMessage(
                workspace_id=workspace_id,
                conversation_session_id=report.conversation_id,
                role="assistant",
                content="This later answer must not alter the queued report.",
                sequence_number=2,
                message_metadata={"research_message_kind": "assistant_final"},
            )
        )
        await session.commit()

    assert await worker.run_once()

    async with database.session_factory() as session:
        report = await session.get(ResearchReport, report_id)
        assert report is not None
        assert report.status == "completed"
        assert set(report.artifact_metadata) == {"pdf", "docx", "xlsx"}
        for report_format, artifact in report.artifact_metadata.items():
            assert isinstance(artifact, dict)
            assert artifact["byte_size"] > 0
            assert len(artifact["checksum_sha256"]) == 64
            key = artifact["storage_key"]
            assert key.startswith(f"workspaces/{workspace_id.hex}/reports/{report_id.hex}/1/")
            chunks = [chunk async for chunk in storage.read_chunks(key)]
            assert sum(map(len, chunks)) == artifact["byte_size"]
            if report_format == "pdf":
                extracted = "\n".join(
                    page.extract_text() or "" for page in PdfReader(BytesIO(b"".join(chunks))).pages
                )
                assert "Revenue was USD 100 million for FY2025" in extracted
                assert "This later answer must not alter" not in extracted


@pytest.mark.asyncio
async def test_worker_dead_letters_report_without_verified_evidence(
    database: Database,
    tmp_path: Path,
) -> None:
    report_id, _, _ = await _create_job(database, with_evidence=False)
    worker = ReportGenerationWorker(
        database,
        LocalDocumentStorage(tmp_path / "private-report-exports"),
    )

    with pytest.raises(ReportGenerationFailure, match="insufficient_verified_evidence"):
        await worker.run_once()

    async with database.session_factory() as session:
        report = await session.get(ResearchReport, report_id)
        assert report is not None
        assert report.status == "failed"
        assert report.failure_code == "insufficient_verified_evidence"
        assert report.dead_lettered_at is not None
        assert report.artifact_metadata == {}


@pytest.mark.asyncio
async def test_report_claim_recovers_expired_leases_and_bounds_retries(
    database: Database,
) -> None:
    repository = ReportRepository()
    report_id, workspace_id, _ = await _create_job(database, with_evidence=True)

    async with database.session_factory() as session:
        first_claim = await repository.claim_next(session, lease_seconds=60, max_attempts=3)
        assert first_claim is not None and first_claim.attempt_count == 1
        report = await session.get(ResearchReport, report_id)
        assert report is not None
        report.lease_expires_at = utc_now()
        await session.commit()

    async with database.session_factory() as session:
        second_claim = await repository.claim_next(session, lease_seconds=60, max_attempts=3)
        assert second_claim is not None and second_claim.attempt_count == 2
        assert second_claim.report_id == report_id
        assert await repository.fail(
            session,
            workspace_id=workspace_id,
            report_id=report_id,
            attempt_count=2,
            failure_code="report_generation_failed",
            retryable=True,
        )

    async with database.session_factory() as session:
        report = await session.get(ResearchReport, report_id)
        assert report is not None and report.status == "queued"
        report.available_at = utc_now()
        await session.commit()
        third_claim = await repository.claim_next(session, lease_seconds=60, max_attempts=3)
        assert third_claim is not None and third_claim.attempt_count == 3
        assert await repository.fail(
            session,
            workspace_id=workspace_id,
            report_id=report_id,
            attempt_count=3,
            failure_code="report_generation_failed",
            retryable=True,
        )

    async with database.session_factory() as session:
        report = await session.get(ResearchReport, report_id)
        assert report is not None and report.status == "failed"
        retried = await repository.retry(
            session,
            workspace_id=workspace_id,
            report_id=report_id,
        )
        assert retried is not None
        assert retried.status == "queued"
        assert retried.attempt_count == 0
        assert retried.dead_lettered_at is None


@pytest.mark.asyncio
async def test_report_lookup_is_workspace_scoped(database: Database) -> None:
    repository = ReportRepository()
    report_id, workspace_id, _ = await _create_job(database, with_evidence=True)

    async with database.session_factory() as session:
        assert await repository.get(
            session,
            workspace_id=workspace_id,
            report_id=report_id,
        )
        assert (
            await repository.get(
                session,
                workspace_id=uuid4(),
                report_id=report_id,
            )
            is None
        )
