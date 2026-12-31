"""Worker process entry point for asynchronous PDF ingestion."""

import asyncio
import logging
import os
import signal
import time
from pathlib import Path
from types import FrameType

from finrag_core.documents.indexing import DocumentIndexingFailure, DocumentIndexingService
from finrag_core.documents.ingestion import DocumentIngestionFailure, DocumentIngestionService
from finrag_core.documents.service import DocumentService
from finrag_core.documents.storage import create_document_storage
from finrag_core.embeddings.service import EmbeddingBatchService
from finrag_core.ingestion import DoclingAnalyzer, PDFExtractionSettings, TesseractOCR
from finrag_core.logging import configure_logging
from finrag_core.observability import configure_telemetry
from finrag_core.persistence.database import Database
from finrag_core.providers.embeddings import (
    EmbeddingProvider,
    LocalSentenceTransformerProvider,
    NvidiaEmbeddingProvider,
    embedding_api_key,
)
from finrag_core.retrieval.vector_search import QdrantVectorIndex
from pydantic import SecretStr

from finrag_worker.jobs.document_indexing import DocumentIndexingWorker
from finrag_worker.jobs.document_ingestion import DocumentIngestionWorker
from finrag_worker.jobs.report_generation import (
    ReportGenerationFailure,
    ReportGenerationWorker,
)

logger = logging.getLogger(__name__)


def _database_url() -> str:
    value = os.environ.get("DATABASE_URL")
    if not value:
        raise RuntimeError("DATABASE_URL must be configured for the FINRAG worker")
    if value.startswith("postgresql://"):
        return value.replace("postgresql://", "postgresql+asyncpg://", 1)
    return value


async def run_worker(stop_event: asyncio.Event | None = None) -> None:
    if stop_event is None:
        stop_event = asyncio.Event()
    poll_seconds = float(os.environ.get("FINRAG_WORKER_POLL_SECONDS", "2"))
    if poll_seconds <= 0:
        raise ValueError("FINRAG_WORKER_POLL_SECONDS must be positive")
    max_bytes = int(os.environ.get("FINRAG_MAX_UPLOAD_MB", "50")) * 1024 * 1024
    workspace_quota_bytes = (
        int(os.environ.get("FINRAG_WORKSPACE_STORAGE_QUOTA_MB", "2048")) * 1024 * 1024
    )
    retention_days = int(os.environ.get("FINRAG_DOCUMENT_RETENTION_DAYS", "30"))
    max_pages = int(os.environ.get("FINRAG_MAX_PDF_PAGES", "500"))
    data_dir = Path(os.environ.get("FINRAG_DATA_DIR", "./data"))
    storage_root = Path(os.environ.get("FINRAG_DOCUMENT_STORAGE_ROOT", str(data_dir / "documents")))
    document_storage = create_document_storage(
        backend=os.environ.get("FINRAG_DOCUMENT_STORAGE_BACKEND", "local").casefold(),
        local_root=storage_root,
        r2_account_id=os.environ.get("R2_ACCOUNT_ID"),
        r2_bucket_name=os.environ.get("R2_BUCKET_NAME"),
        r2_access_key_id=(
            SecretStr(os.environ["R2_ACCESS_KEY_ID"])
            if os.environ.get("R2_ACCESS_KEY_ID")
            else None
        ),
        r2_secret_access_key=(
            SecretStr(os.environ["R2_SECRET_ACCESS_KEY"])
            if os.environ.get("R2_SECRET_ACCESS_KEY")
            else None
        ),
    )
    ocr = TesseractOCR(executable=os.environ.get("FINRAG_TESSERACT_CMD"))
    docling = (
        DoclingAnalyzer()
        if os.environ.get("FINRAG_DOCLING_ENABLED", "").casefold() in {"1", "true", "yes"}
        else None
    )
    embedding_provider_name = os.environ.get("FINRAG_EMBEDDING_PROVIDER", "local").casefold()
    embedding_model = os.environ.get("FINRAG_EMBEDDING_MODEL", "").strip()
    if not embedding_model:
        raise RuntimeError("FINRAG_EMBEDDING_MODEL must be configured")
    if embedding_provider_name == "local":
        embedding_provider: EmbeddingProvider = LocalSentenceTransformerProvider(
            embedding_model,
            batch_size=int(os.environ.get("FINRAG_EMBEDDING_MODEL_BATCH_SIZE", "32")),
            device=os.environ.get("FINRAG_EMBEDDING_DEVICE") or None,
        )
    elif embedding_provider_name == "nvidia":
        api_key = embedding_api_key(os.environ.get("NVIDIA_API_KEY"))
        if api_key is None:
            raise RuntimeError("NVIDIA_API_KEY must be configured for NVIDIA embeddings")
        nvidia_model = os.environ.get("NVIDIA_EMBEDDING_MODEL", "").strip()
        if not nvidia_model:
            raise RuntimeError("NVIDIA_EMBEDDING_MODEL must be configured")
        embedding_provider = NvidiaEmbeddingProvider(
            api_key=api_key,
            base_url=os.environ.get(
                "NVIDIA_BASE_URL",
                "https://integrate.api.nvidia.com/v1",
            ),
            model_name=nvidia_model,
            timeout_seconds=float(os.environ.get("NVIDIA_TIMEOUT_SECONDS", "60")),
            max_retries=int(os.environ.get("NVIDIA_MAX_RETRIES", "2")),
        )
    else:
        raise ValueError("FINRAG_EMBEDDING_PROVIDER must be 'local' or 'nvidia'")
    qdrant_url = os.environ.get("QDRANT_URL", "").strip()
    if not qdrant_url:
        await embedding_provider.aclose()
        raise RuntimeError("QDRANT_URL must be configured for the FINRAG worker")
    qdrant_api_key = embedding_api_key(os.environ.get("QDRANT_API_KEY"))
    vector_index = QdrantVectorIndex(
        url=qdrant_url,
        collection_prefix=os.environ.get("QDRANT_COLLECTION", "finrag_chunks"),
        api_key=qdrant_api_key,
        timeout_seconds=float(os.environ.get("QDRANT_TIMEOUT_SECONDS", "10")),
        max_retries=int(os.environ.get("QDRANT_MAX_RETRIES", "2")),
    )

    database = Database(
        _database_url(),
        pool_size=int(os.environ.get("DATABASE_POOL_SIZE", "5")),
        max_overflow=int(os.environ.get("DATABASE_MAX_OVERFLOW", "10")),
        pool_timeout_seconds=float(os.environ.get("DATABASE_POOL_TIMEOUT_SECONDS", "30")),
        pool_recycle_seconds=int(os.environ.get("DATABASE_POOL_RECYCLE_SECONDS", "1800")),
    )
    try:
        await database.check_connection()
        await vector_index.check_connection()
        document_service = DocumentService(
            document_storage,
            max_file_size_bytes=max_bytes,
            workspace_quota_bytes=workspace_quota_bytes,
            retention_days=retention_days,
        )
        service = DocumentIngestionService(
            document_storage,
            max_document_bytes=max_bytes,
            extraction_settings=PDFExtractionSettings(max_pages=max_pages),
            ocr_backend=ocr,
            docling_analyzer=docling,
        )
        worker = DocumentIngestionWorker(database, service)
        indexing_service = DocumentIndexingService(
            EmbeddingBatchService(
                embedding_provider,
                batch_size=int(os.environ.get("FINRAG_EMBEDDING_BATCH_SIZE", "64")),
            ),
            vector_index,
            vector_batch_size=int(os.environ.get("FINRAG_VECTOR_UPSERT_BATCH_SIZE", "64")),
        )
        indexing_worker = DocumentIndexingWorker(database, indexing_service)
        report_worker = ReportGenerationWorker(
            database,
            document_storage,
            lease_seconds=int(os.environ.get("FINRAG_REPORT_JOB_LEASE_SECONDS", "900")),
            max_attempts=int(os.environ.get("FINRAG_REPORT_MAX_ATTEMPTS", "3")),
        )
        logger.info(
            "FINRAG document worker started (embedding_provider=%s)",
            embedding_provider_name,
        )
        retention_interval_seconds = max(60.0, poll_seconds)
        last_retention_check = 0.0
        while not stop_event.is_set():
            processed = False
            had_failure = False
            for job_worker in (indexing_worker, worker, report_worker):
                try:
                    processed = await job_worker.run_once() or processed
                except DocumentIngestionFailure as exc:
                    logger.error(
                        "Document extraction job failed (failure_code=%s, cause_type=%s)",
                        exc.failure_code.value,
                        type(exc.__cause__).__name__ if exc.__cause__ is not None else "none",
                    )
                    processed = True
                    had_failure = True
                except ReportGenerationFailure as exc:
                    logger.error(
                        "Report generation job failed (failure_code=%s)",
                        exc.failure_code,
                    )
                    processed = True
                    had_failure = True
                except DocumentIndexingFailure as exc:
                    logger.error(
                        "Document indexing job failed (failure_code=%s, cause_type=%s)",
                        exc.failure_code.value,
                        type(exc.__cause__).__name__ if exc.__cause__ is not None else "none",
                    )
                    processed = True
                    had_failure = True
            now = time.monotonic()
            if now - last_retention_check >= retention_interval_seconds:
                async with database.session_factory() as session:
                    processed = (
                        await document_service.purge_expired_documents(session)
                    ) > 0 or processed
                last_retention_check = now
            if not processed or had_failure:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
                except TimeoutError:
                    pass
    finally:
        try:
            await vector_index.aclose()
        finally:
            try:
                await document_storage.aclose()
            finally:
                try:
                    await embedding_provider.aclose()
                finally:
                    await database.dispose()


def main() -> None:
    configure_logging()
    telemetry_runtime = configure_telemetry(
        service_name="finrag-worker",
        endpoint=os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"),
    )

    async def serve() -> None:
        loop = asyncio.get_running_loop()
        stop_event = asyncio.Event()
        previous_handler = signal.getsignal(signal.SIGTERM)

        def request_shutdown(_: int, __: FrameType | None) -> None:
            loop.call_soon_threadsafe(stop_event.set)

        signal.signal(signal.SIGTERM, request_shutdown)
        try:
            await run_worker(stop_event)
        finally:
            signal.signal(signal.SIGTERM, previous_handler)

    try:
        asyncio.run(serve())
    finally:
        if telemetry_runtime is not None:
            telemetry_runtime.shutdown()


if __name__ == "__main__":
    main()
