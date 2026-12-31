import hashlib
from collections.abc import AsyncIterator, Sequence
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4

import pymupdf
import pytest
import pytest_asyncio
from finrag_core.documents.indexing import DocumentIndexingFailure, DocumentIndexingService
from finrag_core.documents.ingestion import DocumentIngestionFailure, DocumentIngestionService
from finrag_core.documents.jobs import DocumentJobLifecycle
from finrag_core.documents.service import DocumentService
from finrag_core.documents.status import DocumentStatus, ProcessingFailureCode, ProcessingJobStatus
from finrag_core.documents.storage import LocalDocumentStorage
from finrag_core.embeddings.service import EmbeddingBatchService, EmbeddingSpace
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import (
    Base,
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentProcessingJob,
    DocumentTable,
    DocumentVersion,
    User,
    Workspace,
)
from finrag_core.providers.embeddings import (
    EmbeddingInputType,
    EmbeddingResponse,
)
from finrag_core.retrieval.vector_search import VectorIndexError, VectorPoint
from finrag_worker.jobs.document_indexing import DocumentIndexingWorker
from finrag_worker.jobs.document_ingestion import DocumentIngestionWorker
from openpyxl import Workbook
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
            metadata_json={"format": "pdf"},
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
    async with database.session_factory() as session:
        indexing_job = await session.scalar(
            select(DocumentProcessingJob).where(
                DocumentProcessingJob.document_version_id == version.id,
                DocumentProcessingJob.job_type == "document_indexing",
            )
        )
    assert indexing_job is not None
    assert indexing_job.status == ProcessingJobStatus.QUEUED.value


class _DeterministicEmbeddingProvider:
    provider_name = "test"
    model_name = "test-embedding-model"

    def __init__(self) -> None:
        self.fail_next = False
        self.fail_on_call: int | None = None
        self.calls = 0

    async def embed(
        self,
        texts: Sequence[str],
        *,
        input_type: EmbeddingInputType = "document",
    ) -> EmbeddingResponse:
        self.calls += 1
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("controlled embedding failure")
        if self.fail_on_call == self.calls:
            raise RuntimeError("controlled later embedding failure")
        return EmbeddingResponse(
            provider=self.provider_name,
            model=self.model_name,
            vectors=[[float(index + 1), 0.5, 0.25] for index, _ in enumerate(texts)],
            token_count=len(texts),
            latency_ms=1,
        )

    async def aclose(self) -> None:
        return None


class _MemoryVectorIndex:
    def __init__(self) -> None:
        self.points: dict[UUID, VectorPoint] = {}
        self.fail_on_upsert_number: int | None = None
        self.upsert_calls = 0
        self.has_failed = False

    async def delete_document_version(
        self,
        space: EmbeddingSpace,
        *,
        workspace_id: UUID,
        document_id: UUID,
        document_version_id: UUID,
    ) -> None:
        self.points = {
            chunk_id: point
            for chunk_id, point in self.points.items()
            if not (
                point.workspace_id == workspace_id
                and point.document_id == document_id
                and point.document_version_id == document_version_id
            )
        }

    async def upsert(self, space: EmbeddingSpace, points: Sequence[VectorPoint]) -> None:
        self.upsert_calls += 1
        if self.fail_on_upsert_number == self.upsert_calls and not self.has_failed:
            self.has_failed = True
            raise VectorIndexError("controlled partial upsert failure")
        self.points.update({point.chunk_id: point for point in points})

    async def delete_document(self, *, workspace_id: UUID, document_id: UUID) -> None:
        self.points = {
            chunk_id: point
            for chunk_id, point in self.points.items()
            if not (point.workspace_id == workspace_id and point.document_id == document_id)
        }

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_indexing_is_idempotent_and_recovers_from_partial_vector_upsert(
    database: Database,
    tmp_path: Path,
) -> None:
    content = _financial_pdf()
    storage = LocalDocumentStorage(tmp_path / "private-documents")
    ingestion_job_id = await _create_queued_job(database, storage, content)
    ingestion_worker = DocumentIngestionWorker(
        database,
        DocumentIngestionService(storage, max_document_bytes=1024 * 1024),
    )
    assert await ingestion_worker.run_once()

    async with database.session_factory() as session:
        indexing_job = await session.scalar(
            select(DocumentProcessingJob).where(
                DocumentProcessingJob.job_type == "document_indexing"
            )
        )
        assert indexing_job is not None
        indexing_job_id = indexing_job.id
        indexed_version = await session.get(DocumentVersion, indexing_job.document_version_id)
        assert indexed_version is not None
        document = await session.get(Document, indexed_version.document_id)
        assert document is not None

    provider = _DeterministicEmbeddingProvider()
    vector_index = _MemoryVectorIndex()
    vector_index.fail_on_upsert_number = 2
    indexing_service = DocumentIndexingService(
        EmbeddingBatchService(provider, batch_size=1),
        vector_index,
        vector_batch_size=1,
    )
    indexing_worker = DocumentIndexingWorker(database, indexing_service)
    document_service = DocumentService(
        storage,
        max_file_size_bytes=1024 * 1024,
        workspace_quota_bytes=10 * 1024 * 1024,
        retention_days=1,
    )

    with pytest.raises(DocumentIndexingFailure):
        await indexing_worker.run_once()
    assert vector_index.points
    async with database.session_factory() as session:
        failed_job = await session.get(DocumentProcessingJob, indexing_job_id)
        failed_document = await session.get(Document, document.id)
        assert failed_job is not None
        assert failed_document is not None
        assert failed_job.status == ProcessingJobStatus.QUEUED.value
        assert failed_document.status == DocumentStatus.QUEUED.value
        failed_job.available_at = failed_job.created_at
        await session.commit()

    assert await indexing_worker.run_once()
    async with database.session_factory() as session:
        ready_job = await session.get(DocumentProcessingJob, indexing_job_id)
        ready_document = await session.get(Document, document.id)
        chunks = list(await session.scalars(select(DocumentChunk)))
        extraction_job = await session.get(DocumentProcessingJob, ingestion_job_id)
    assert ready_job is not None
    assert ready_document is not None
    assert extraction_job is not None
    assert ready_job.status == ProcessingJobStatus.SUCCEEDED.value
    assert ready_document.status == DocumentStatus.READY.value
    assert extraction_job.status == ProcessingJobStatus.SUCCEEDED.value
    assert len(chunks) == len(vector_index.points)
    assert {chunk.id for chunk in chunks} == set(vector_index.points)
    assert all(
        chunk.metadata_json["embedding_provider"] == "test"
        and chunk.metadata_json["embedding_model"] == "test-embedding-model"
        and chunk.metadata_json["indexing_version"] == "1"
        and "bm25_tokens" in chunk.metadata_json
        for chunk in chunks
    )

    async with database.session_factory() as session:
        repeated_job_id = await indexing_service.enqueue_reindex(
            session,
            workspace_id=ready_document.workspace_id,
            document_id=ready_document.id,
            document_version_id=ready_job.document_version_id,
        )
        duplicate_reindex_id = await indexing_service.enqueue_reindex(
            session,
            workspace_id=ready_document.workspace_id,
            document_id=ready_document.id,
            document_version_id=ready_job.document_version_id,
        )
        assert duplicate_reindex_id == repeated_job_id
    assert await indexing_worker.run_once()
    async with database.session_factory() as session:
        repeated = await session.get(DocumentProcessingJob, repeated_job_id)
        repeated_chunks = list(await session.scalars(select(DocumentChunk)))
    assert repeated is not None
    assert repeated.status == ProcessingJobStatus.SUCCEEDED.value
    assert len(repeated_chunks) == len(vector_index.points)

    async with database.session_factory() as session:
        owner = await session.scalar(
            select(User)
            .join(Workspace, Workspace.owner_user_id == User.id)
            .where(Workspace.id == ready_document.workspace_id)
        )
        assert owner is not None
        deleted = await document_service.delete(
            session,
            workspace_id=ready_document.workspace_id,
            user_id=owner.id,
            document_id=ready_document.id,
        )
    assert deleted.document_id == ready_document.id
    assert await indexing_worker.run_once()
    async with database.session_factory() as session:
        cleanup_jobs = list(
            await session.scalars(
                select(DocumentProcessingJob).where(
                    DocumentProcessingJob.job_type == "document_index_delete"
                )
            )
        )
        remaining_chunks = list(await session.scalars(select(DocumentChunk)))
    assert cleanup_jobs
    assert all(job.status == ProcessingJobStatus.SUCCEEDED.value for job in cleanup_jobs)
    assert not vector_index.points
    assert remaining_chunks == []
    async with database.session_factory() as session:
        purged = await document_service.purge_expired_documents(
            session,
            now=deleted.retention_until,
        )
    assert purged == 1


@pytest.mark.asyncio
async def test_embedding_failure_keeps_document_unready_and_retry_completes(
    database: Database,
    tmp_path: Path,
) -> None:
    storage = LocalDocumentStorage(tmp_path / "private-documents")
    ingestion_job_id = await _create_queued_job(database, storage, _financial_pdf())
    ingestion_worker = DocumentIngestionWorker(
        database,
        DocumentIngestionService(storage, max_document_bytes=1024 * 1024),
    )
    assert await ingestion_worker.run_once()
    async with database.session_factory() as session:
        indexing_job = await session.scalar(
            select(DocumentProcessingJob).where(
                DocumentProcessingJob.job_type == "document_indexing"
            )
        )
        assert indexing_job is not None
        job_id = indexing_job.id
        version = await session.get(DocumentVersion, indexing_job.document_version_id)
        assert version is not None
        document_id = version.document_id

    provider = _DeterministicEmbeddingProvider()
    provider.fail_on_call = 2
    vector_index = _MemoryVectorIndex()
    worker = DocumentIndexingWorker(
        database,
        DocumentIndexingService(
            EmbeddingBatchService(provider, batch_size=1),
            vector_index,
            vector_batch_size=1,
        ),
    )
    with pytest.raises(DocumentIndexingFailure):
        await worker.run_once()
    assert vector_index.points
    async with database.session_factory() as session:
        failed_job = await session.get(DocumentProcessingJob, job_id)
        failed_document = await session.get(Document, document_id)
        extraction_job = await session.get(DocumentProcessingJob, ingestion_job_id)
        assert failed_job is not None
        assert failed_document is not None
        assert extraction_job is not None
        assert failed_job.status == ProcessingJobStatus.QUEUED.value
        assert failed_document.status == DocumentStatus.QUEUED.value
        assert extraction_job.status == ProcessingJobStatus.SUCCEEDED.value
        failed_job.available_at = failed_job.created_at
        await session.commit()

    assert await worker.run_once()
    async with database.session_factory() as session:
        completed_job = await session.get(DocumentProcessingJob, job_id)
        completed_document = await session.get(Document, document_id)
    assert completed_job is not None
    assert completed_document is not None
    assert completed_job.status == ProcessingJobStatus.SUCCEEDED.value
    assert completed_document.status == DocumentStatus.READY.value
    assert vector_index.points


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


@pytest.mark.asyncio
async def test_csv_and_xlsx_uploads_are_extracted_indexed_and_only_then_ready(
    database: Database,
    tmp_path: Path,
) -> None:
    storage = LocalDocumentStorage(tmp_path / "private-documents")
    document_service = DocumentService(
        storage,
        max_file_size_bytes=1024 * 1024,
        workspace_quota_bytes=10 * 1024 * 1024,
        retention_days=1,
    )
    csv_content = b"FY2025 Consolidated Revenue,USD millions\nRevenue,1250\nNet income,125\n"
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "FY2025 Consolidated"
    sheet.append(["Metric", "USD millions"])
    sheet.append(["Revenue", 1250])
    xlsx_stream = BytesIO()
    workbook.save(xlsx_stream)
    workbook.close()
    uploads = [
        (
            "Annual Report FY2025.csv",
            csv_content,
            "text/csv",
        ),
        (
            "results.xlsx",
            xlsx_stream.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    ]

    async with database.session_factory() as session:
        owner = User(email=f"{uuid4().hex}@worker.test", display_name="Dataset owner")
        workspace = Workspace(name="Dataset workspace", slug=f"ws-{uuid4().hex}", owner=owner)
        session.add_all([owner, workspace])
        await session.commit()
        workspace_id = workspace.id
        owner_id = owner.id

    uploaded_ids = []
    for filename, content, media_type in uploads:
        async with database.session_factory() as session:
            result = await document_service.upload(
                session,
                workspace_id=workspace_id,
                user_id=owner_id,
                source=BytesIO(content),
                filename=filename,
                declared_media_type=media_type,
            )
        assert result.created
        assert result.document.status is DocumentStatus.QUEUED
        uploaded_ids.append(result.document.id)

    ingestion_worker = DocumentIngestionWorker(
        database,
        DocumentIngestionService(storage, max_document_bytes=1024 * 1024),
    )
    vector_index = _MemoryVectorIndex()
    indexing_worker = DocumentIndexingWorker(
        database,
        DocumentIndexingService(
            EmbeddingBatchService(_DeterministicEmbeddingProvider(), batch_size=4),
            vector_index,
        ),
    )

    assert await ingestion_worker.run_once()
    assert await ingestion_worker.run_once()
    async with database.session_factory() as session:
        before_index = list(
            await session.scalars(
                select(Document).where(Document.id.in_(uploaded_ids)).order_by(Document.id)
            )
        )
        persisted_tables = list(
            await session.scalars(
                select(DocumentTable).where(DocumentTable.workspace_id == workspace_id)
            )
        )
    assert len(before_index) == 2
    assert all(document.status == DocumentStatus.INDEXING.value for document in before_index)
    assert len(persisted_tables) == 2
    assert all(
        "Revenue" in " ".join(str(cell) for row in table.cells_json for cell in row)
        for table in persisted_tables
    )

    assert await indexing_worker.run_once()
    assert await indexing_worker.run_once()
    async with database.session_factory() as session:
        indexed_documents = list(
            await session.scalars(select(Document).where(Document.id.in_(uploaded_ids)))
        )
        indexed_chunks = list(
            await session.scalars(
                select(DocumentChunk).where(DocumentChunk.workspace_id == workspace_id)
            )
        )
    indexed_documents_by_id = {document.id: document for document in indexed_documents}
    assert all(document.status == DocumentStatus.READY.value for document in indexed_documents)
    assert indexed_chunks
    assert {point.document_id for point in vector_index.points.values()} == set(uploaded_ids)
    csv_document = indexed_documents_by_id[uploaded_ids[0]]
    xlsx_document = indexed_documents_by_id[uploaded_ids[1]]
    csv_metadata = csv_document.metadata_json.get("extraction")
    xlsx_metadata = xlsx_document.metadata_json.get("extraction")
    assert isinstance(csv_metadata, dict)
    assert isinstance(xlsx_metadata, dict)
    classification = csv_metadata.get("classification")
    assert isinstance(classification, dict)
    assert classification.get("value") == "annual_report"
    assert csv_metadata.get("fiscal_periods_observed") == ["2025"]
    accounting_basis = csv_metadata.get("accounting_basis_observed")
    assert isinstance(accounting_basis, list)
    assert "consolidated" in accounting_basis
    assert xlsx_metadata.get("table_count") == 1


@pytest.mark.asyncio
async def test_retryable_ingestion_failures_back_off_and_dead_letter_at_attempt_limit(
    database: Database,
    tmp_path: Path,
) -> None:
    storage = LocalDocumentStorage(tmp_path / "private-documents")
    job_id = await _create_queued_job(database, storage, _financial_pdf())
    lifecycle = DocumentJobLifecycle()

    async with database.session_factory() as session:
        await lifecycle.start(session, job_id)
        await lifecycle.mark_failed(
            session,
            job_id,
            ProcessingFailureCode.PROCESSING_FAILED,
            retryable=True,
        )
    async with database.session_factory() as session:
        job = await session.get(DocumentProcessingJob, job_id)
        assert job is not None
        version = await session.get(DocumentVersion, job.document_version_id)
        assert version is not None
        document = await session.get(Document, version.document_id)
        assert document is not None
        assert job.status == ProcessingJobStatus.QUEUED.value
        assert job.attempt_count == 1
        assert job.dead_lettered_at is None
        assert document.status == DocumentStatus.QUEUED.value
        job.available_at = job.created_at
        job.attempt_count = 4
        await session.commit()
        await lifecycle.start(session, job_id)
        await lifecycle.mark_failed(
            session,
            job_id,
            ProcessingFailureCode.PROCESSING_FAILED,
            retryable=True,
        )

    async with database.session_factory() as session:
        dead_letter = await session.get(DocumentProcessingJob, job_id)
        assert dead_letter is not None
        dead_document = await session.get(Document, document.id)
    assert dead_letter.status == ProcessingJobStatus.FAILED.value
    assert dead_letter.attempt_count == 5
    assert dead_letter.dead_lettered_at is not None
    assert dead_document is not None
    assert dead_document.status == DocumentStatus.FAILED.value
