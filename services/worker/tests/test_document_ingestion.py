import hashlib
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import UUID, uuid4

import pymupdf
import pytest
import pytest_asyncio
from finrag_core.documents.ingestion import DocumentIngestionFailure, DocumentIngestionService
from finrag_core.documents.status import DocumentStatus, ProcessingFailureCode, ProcessingJobStatus
from finrag_core.documents.storage import LocalDocumentStorage
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import (
    Base,
    Document,
    DocumentPage,
    DocumentProcessingJob,
    DocumentTable,
    DocumentVersion,
    User,
    Workspace,
)
from finrag_worker.jobs.document_ingestion import DocumentIngestionWorker
from sqlalchemy import event, select
from sqlalchemy.engine.interfaces import DBAPIConnection


@pytest_asyncio.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(f"sqlite+aiosqlite:///{(tmp_path / 'worker.db').as_posix()}")

    @event.listens_for(database.engine.sync_engine, "connect")
    def enable_foreign_keys(connection: DBAPIConnection, _: object) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield database
    await database.dispose()


def _financial_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((60, 82), "Results (USD millions)", fontsize=14)
    x_positions = [60, 250, 390, 550]
    y_positions = [120, 150, 180]
    for y in y_positions:
        page.draw_line((x_positions[0], y), (x_positions[-1], y), width=0.8)
    for x in x_positions:
        page.draw_line((x, y_positions[0]), (x, y_positions[-1]), width=0.8)
    for row_index, row in enumerate([["Metric", "2025", "2024"], ["Revenue", "100", "90"]]):
        for column_index, value in enumerate(row):
            page.insert_text(
                (x_positions[column_index] + 8, y_positions[row_index] + 20),
                value,
                fontsize=10,
            )
    content = document.tobytes()
    document.close()
    return content


async def _byte_chunks(content: bytes) -> AsyncIterator[bytes]:
    yield content


async def _create_queued_job(
    database: Database,
    storage: LocalDocumentStorage,
    content: bytes,
    *,
    checksum: str | None = None,
) -> UUID:
    key = uuid4().hex
    await storage.put(key, _byte_chunks(content))
    digest = checksum or hashlib.sha256(content).hexdigest()
    async with database.session_factory() as session:
        owner = User(email=f"{uuid4().hex}@worker.test", display_name="Worker owner")
        workspace = Workspace(name="Worker workspace", slug=f"ws-{uuid4().hex}", owner=owner)
        session.add_all([owner, workspace])
        await session.flush()
        document = Document(
            workspace_id=workspace.id,
            uploaded_by_user_id=owner.id,
            original_filename="results.pdf",
            storage_key=key,
            media_type="application/pdf",
            status=DocumentStatus.QUEUED.value,
        )
        session.add(document)
        await session.flush()
        version = DocumentVersion(
            workspace_id=workspace.id,
            document_id=document.id,
            version_number=1,
            content_hash=digest,
            byte_size=len(content),
        )
        session.add(version)
        await session.flush()
        job = DocumentProcessingJob(
            workspace_id=workspace.id,
            document_version_id=version.id,
            job_type="document_ingestion",
            status=ProcessingJobStatus.QUEUED.value,
        )
        session.add(job)
        await session.commit()
        return job.id


@pytest.mark.asyncio
async def test_worker_extracts_and_persists_version_scoped_page_and_table(
    database: Database,
    tmp_path: Path,
) -> None:
    content = _financial_pdf()
    storage = LocalDocumentStorage(tmp_path / "private-documents")
    job_id = await _create_queued_job(database, storage, content)
    service = DocumentIngestionService(storage, max_document_bytes=1024 * 1024)
    worker = DocumentIngestionWorker(database, service)

    assert await worker.run_once()

    async with database.session_factory() as session:
        job = await session.get(DocumentProcessingJob, job_id)
        version = await session.scalar(
            select(DocumentVersion)
            .join(
                DocumentProcessingJob,
                DocumentProcessingJob.document_version_id == DocumentVersion.id,
            )
            .where(DocumentProcessingJob.id == job_id)
        )
        page = await session.scalar(select(DocumentPage))
        table = await session.scalar(select(DocumentTable))
        document = None
        if version is not None:
            document = await session.scalar(
                select(Document).where(Document.id == version.document_id)
            )

    assert job is not None
    assert job.status == ProcessingJobStatus.SUCCEEDED.value
    assert document is not None
    assert document.status == DocumentStatus.INDEXING.value
    assert version is not None
    assert version.parser_name == "pymupdf"
    assert page is not None
    assert page.page_number == 1
    assert "Revenue" in page.text
    assert table is not None
    assert table.cells_json == [["Metric", "2025", "2024"], ["Revenue", "100", "90"]]
    assert table.metadata_json["currency_code"] == "USD"
    assert table.metadata_json["units_by_column"] == [None, "millions", "millions"]


@pytest.mark.asyncio
async def test_worker_marks_checksum_failure_without_persisting_extraction(
    database: Database,
    tmp_path: Path,
) -> None:
    content = _financial_pdf()
    storage = LocalDocumentStorage(tmp_path / "private-documents")
    job_id = await _create_queued_job(database, storage, content, checksum="0" * 64)
    service = DocumentIngestionService(storage, max_document_bytes=1024 * 1024)
    worker = DocumentIngestionWorker(database, service)

    with pytest.raises(DocumentIngestionFailure):
        await worker.run_once()

    async with database.session_factory() as session:
        job = await session.get(DocumentProcessingJob, job_id)
        version = await session.scalar(
            select(DocumentVersion)
            .join(
                DocumentProcessingJob,
                DocumentProcessingJob.document_version_id == DocumentVersion.id,
            )
            .where(DocumentProcessingJob.id == job_id)
        )
        document = None
        if version is not None:
            document = await session.scalar(
                select(Document).where(Document.id == version.document_id)
            )
        pages = list(await session.scalars(select(DocumentPage)))

    assert job is not None
    assert job.status == ProcessingJobStatus.FAILED.value
    assert job.error_code == ProcessingFailureCode.CHECKSUM_MISMATCH.value
    assert document is not None
    assert document.status == DocumentStatus.FAILED.value
    assert pages == []
