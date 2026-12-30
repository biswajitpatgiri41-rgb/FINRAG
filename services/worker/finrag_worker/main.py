"""Worker process entry point for asynchronous PDF ingestion."""

import asyncio
import logging
import os
from pathlib import Path

from finrag_core.documents.ingestion import DocumentIngestionFailure, DocumentIngestionService
from finrag_core.documents.storage import LocalDocumentStorage
from finrag_core.ingestion import DoclingAnalyzer, PDFExtractionSettings, TesseractOCR
from finrag_core.persistence.database import Database

from finrag_worker.jobs.document_ingestion import DocumentIngestionWorker

logger = logging.getLogger(__name__)


def _database_url() -> str:
    value = os.environ.get("DATABASE_URL")
    if not value:
        raise RuntimeError("DATABASE_URL must be configured for the FINRAG worker")
    if value.startswith("postgresql://"):
        return value.replace("postgresql://", "postgresql+asyncpg://", 1)
    return value


async def run_worker() -> None:
    poll_seconds = float(os.environ.get("FINRAG_WORKER_POLL_SECONDS", "2"))
    if poll_seconds <= 0:
        raise ValueError("FINRAG_WORKER_POLL_SECONDS must be positive")
    max_bytes = int(os.environ.get("FINRAG_MAX_UPLOAD_MB", "50")) * 1024 * 1024
    max_pages = int(os.environ.get("FINRAG_MAX_PDF_PAGES", "500"))
    data_dir = Path(os.environ.get("FINRAG_DATA_DIR", "./data"))
    storage_root = Path(os.environ.get("FINRAG_DOCUMENT_STORAGE_ROOT", str(data_dir / "documents")))
    ocr = TesseractOCR(executable=os.environ.get("FINRAG_TESSERACT_CMD"))
    docling = (
        DoclingAnalyzer()
        if os.environ.get("FINRAG_DOCLING_ENABLED", "").casefold() in {"1", "true", "yes"}
        else None
    )

    database = Database(_database_url())
    try:
        await database.check_connection()
        service = DocumentIngestionService(
            LocalDocumentStorage(storage_root),
            max_document_bytes=max_bytes,
            extraction_settings=PDFExtractionSettings(max_pages=max_pages),
            ocr_backend=ocr,
            docling_analyzer=docling,
        )
        worker = DocumentIngestionWorker(database, service)
        logger.info("FINRAG PDF ingestion worker started")
        while True:
            try:
                processed = await worker.run_once()
            except DocumentIngestionFailure as exc:
                logger.error(
                    "Document job failed (failure_code=%s, cause_type=%s)",
                    exc.failure_code.value,
                    type(exc.__cause__).__name__ if exc.__cause__ is not None else "none",
                )
                processed = True
            if not processed:
                await asyncio.sleep(poll_seconds)
    finally:
        await database.dispose()


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
