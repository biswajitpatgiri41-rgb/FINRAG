"""Worker-side document extraction orchestration shared by FINRAG services."""

import asyncio
import hashlib
from collections.abc import Callable
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.documents.errors import (
    DocumentIntegrityError,
    DocumentServiceError,
    DocumentStorageError,
)
from finrag_core.documents.jobs import DocumentJobLifecycle
from finrag_core.documents.status import ProcessingFailureCode
from finrag_core.documents.storage import DocumentStorage
from finrag_core.documents.validation import DocumentFormat
from finrag_core.ingestion.docling import DoclingUnavailableError
from finrag_core.ingestion.financial import FinancialExtractionSettings, extract_document
from finrag_core.ingestion.ocr import OCRBackend
from finrag_core.ingestion.pdf import (
    DoclingLayoutAnalyzer,
    PDFExtractionSettings,
)
from finrag_core.ingestion.schemas import DocumentExtraction
from finrag_core.persistence.repositories import DocumentExtractionRepository


class DocumentIngestionFailure(RuntimeError):
    def __init__(
        self,
        message: str,
        failure_code: ProcessingFailureCode,
        *,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.failure_code = failure_code
        self.retryable = retryable


class DocumentIngestionService:
    def __init__(
        self,
        storage: DocumentStorage,
        *,
        max_document_bytes: int,
        extraction_settings: PDFExtractionSettings | None = None,
        financial_settings: FinancialExtractionSettings | None = None,
        ocr_backend: OCRBackend | None = None,
        docling_analyzer: DoclingLayoutAnalyzer | None = None,
        extractor: Callable[..., DocumentExtraction] = extract_document,
        lifecycle: DocumentJobLifecycle | None = None,
        repository: DocumentExtractionRepository | None = None,
    ) -> None:
        if max_document_bytes < 1:
            raise ValueError("max_document_bytes must be positive")
        self._storage = storage
        self._max_document_bytes = max_document_bytes
        self._extraction_settings = extraction_settings or PDFExtractionSettings()
        self._financial_settings = financial_settings or FinancialExtractionSettings()
        self._ocr_backend = ocr_backend
        self._docling_analyzer = docling_analyzer
        self._extractor = extractor
        self._lifecycle = lifecycle or DocumentJobLifecycle()
        self._repository = repository or DocumentExtractionRepository()

    async def process(self, session: AsyncSession, job_id: UUID) -> DocumentExtraction:
        await self._lifecycle.start(session, job_id)
        try:
            source = await self._repository.get_job_source(session, job_id)
            if source is None:
                raise DocumentIngestionFailure(
                    "Processing job source is unavailable",
                    ProcessingFailureCode.INVALID_DOCUMENT,
                )
            job, version, document = source
            if job.job_type != "document_ingestion":
                raise DocumentIngestionFailure(
                    "This worker only extracts document-ingestion jobs",
                    ProcessingFailureCode.INVALID_DOCUMENT,
                )
            stored_format = document.metadata_json.get("format")
            if stored_format is None and document.media_type == "application/pdf":
                stored_format = DocumentFormat.PDF.value
            try:
                document_format = DocumentFormat(str(stored_format))
            except ValueError as exc:
                raise DocumentIngestionFailure(
                    "Stored document format is unavailable or unsupported",
                    ProcessingFailureCode.INVALID_DOCUMENT,
                ) from exc
            content, checksum = await self._read_verified_content(document.storage_key)
            if len(content) != version.byte_size or checksum != version.content_hash:
                raise DocumentIngestionFailure(
                    "Stored document integrity verification failed",
                    ProcessingFailureCode.CHECKSUM_MISMATCH,
                )

            extraction = await asyncio.to_thread(
                self._extractor,
                content,
                document_id=document.id,
                document_version_id=version.id,
                filename=document.original_filename,
                document_format=document_format,
                ocr_backend=self._ocr_backend,
                docling_analyzer=self._docling_analyzer,
                pdf_settings=self._extraction_settings,
                financial_settings=self._financial_settings,
            )
            await self._repository.replace_extraction(
                session,
                workspace_id=job.workspace_id,
                extraction=extraction,
            )
            await self._lifecycle.mark_indexing(session, job_id)
            await self._lifecycle.mark_extraction_complete(session, job_id)
            return extraction
        except DocumentIngestionFailure as exc:
            await session.rollback()
            await self._lifecycle.mark_failed(
                session,
                job_id,
                exc.failure_code,
                retryable=exc.retryable,
            )
            raise
        except asyncio.CancelledError:
            await session.rollback()
            await self._lifecycle.mark_failed(
                session,
                job_id,
                ProcessingFailureCode.PROCESSING_FAILED,
                retryable=True,
            )
            raise
        except DocumentIntegrityError as exc:
            await session.rollback()
            await self._lifecycle.mark_failed(
                session,
                job_id,
                ProcessingFailureCode.CHECKSUM_MISMATCH,
            )
            raise DocumentIngestionFailure(
                "Document extraction or persistence failed",
                ProcessingFailureCode.CHECKSUM_MISMATCH,
            ) from exc
        except DoclingUnavailableError as exc:
            await session.rollback()
            await self._lifecycle.mark_failed(
                session, job_id, ProcessingFailureCode.PROCESSING_FAILED
            )
            raise DocumentIngestionFailure(
                "Configured document layout enrichment is unavailable",
                ProcessingFailureCode.PROCESSING_FAILED,
            ) from exc
        except (DocumentStorageError, OSError, SQLAlchemyError, RuntimeError) as exc:
            await session.rollback()
            await self._lifecycle.mark_failed(
                session,
                job_id,
                ProcessingFailureCode.PROCESSING_FAILED,
                retryable=True,
            )
            raise DocumentIngestionFailure(
                "Document extraction or persistence failed",
                ProcessingFailureCode.PROCESSING_FAILED,
                retryable=True,
            ) from exc
        except (DocumentServiceError, ValueError) as exc:
            await session.rollback()
            await self._lifecycle.mark_failed(
                session, job_id, ProcessingFailureCode.INVALID_DOCUMENT
            )
            raise DocumentIngestionFailure(
                "Document extraction or persistence failed",
                ProcessingFailureCode.INVALID_DOCUMENT,
            ) from exc

    async def _read_verified_content(self, storage_key: str) -> tuple[bytes, str]:
        content = bytearray()
        digest = hashlib.sha256()
        async for chunk in self._storage.read_chunks(storage_key):
            if len(content) + len(chunk) > self._max_document_bytes:
                raise DocumentIngestionFailure(
                    "Stored document exceeds the worker size limit",
                    ProcessingFailureCode.INVALID_DOCUMENT,
                )
            content.extend(chunk)
            digest.update(chunk)
        return bytes(content), digest.hexdigest()
