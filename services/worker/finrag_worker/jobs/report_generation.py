"""Claim durable report jobs and render verified conversation outputs."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from io import BytesIO
from typing import Any

from finrag_core.agents.schemas import ToolExecutionRecord
from finrag_core.documents.errors import DocumentStorageError
from finrag_core.documents.storage import (
    DocumentStorage,
    make_workspace_report_storage_key,
)
from finrag_core.observability import tracer
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import ChatMessage, ConversationSession, ToolExecution
from finrag_core.persistence.reporting import ReportJobClaim, ReportRepository
from finrag_core.reports import (
    ReportCreateOptions,
    ReportEvidenceError,
    build_financial_report,
    render_report,
)
from opentelemetry.trace import Status, StatusCode
from sqlalchemy import select

logger = logging.getLogger(__name__)


class ReportGenerationFailure(RuntimeError):
    def __init__(self, failure_code: str) -> None:
        super().__init__(failure_code)
        self.failure_code = failure_code


class ReportGenerationWorker:
    def __init__(
        self,
        database: Database,
        storage: DocumentStorage,
        *,
        lease_seconds: int = 900,
        max_attempts: int = 3,
    ) -> None:
        if lease_seconds < 60:
            raise ValueError("Report job leases must be at least 60 seconds")
        if not 1 <= max_attempts <= 10:
            raise ValueError("Report generation attempts must be between 1 and 10")
        self._database = database
        self._storage = storage
        self._lease_seconds = lease_seconds
        self._max_attempts = max_attempts
        self._repository = ReportRepository()

    async def run_once(self) -> bool:
        async with self._database.session_factory() as session:
            claim = await self._repository.claim_next(
                session,
                lease_seconds=self._lease_seconds,
                max_attempts=self._max_attempts,
            )
        if claim is None:
            return False
        if claim.exhausted:
            return True

        started = time.perf_counter()
        with tracer().start_as_current_span("report.generation") as span:
            span.set_attribute("report.id", str(claim.report_id))
            span.set_attribute("report.attempt", claim.attempt_count)
            artifacts: dict[str, Any] = {}
            try:
                options = ReportCreateOptions.model_validate(claim.request_json)
                answer, executions = await self._load_research(claim)
                report = build_financial_report(
                    report_id=claim.report_id,
                    options=options,
                    answer=answer,
                    executions=executions,
                )
                for report_format in options.formats:
                    rendered = render_report(report, report_format)
                    key = make_workspace_report_storage_key(
                        claim.workspace_id,
                        claim.report_id,
                        report_format.value,
                        claim.attempt_count,
                    )
                    stored = await self._storage.put(key, _bytes(rendered.content))
                    artifacts[report_format.value] = {
                        "format": report_format.value,
                        "storage_key": key,
                        "content_type": rendered.content_type,
                        "byte_size": stored.byte_size,
                        "checksum_sha256": stored.checksum_sha256,
                        "attempt_count": claim.attempt_count,
                    }
                async with self._database.session_factory() as session:
                    completed = await self._repository.complete(
                        session,
                        report_id=claim.report_id,
                        attempt_count=claim.attempt_count,
                        artifact_metadata=artifacts,
                    )
                if not completed:
                    await self._delete_unpublished(claim, artifacts)
                    logger.warning(
                        "Report worker lost its lease before completion (report_id=%s)",
                        claim.report_id,
                    )
                return True
            except ReportEvidenceError as error:
                span.set_status(Status(StatusCode.ERROR))
                span.set_attribute("error.type", type(error).__name__)
                await self._delete_unpublished(claim, artifacts)
                await self._record_failure(claim, "insufficient_verified_evidence", retryable=False)
                raise ReportGenerationFailure("insufficient_verified_evidence") from error
            except Exception as error:
                span.set_status(Status(StatusCode.ERROR))
                span.set_attribute("error.type", type(error).__name__)
                await self._delete_unpublished(claim, artifacts)
                await self._record_failure(claim, "report_generation_failed", retryable=True)
                logger.error(
                    "Report generation attempt failed (report_id=%s, cause_type=%s)",
                    claim.report_id,
                    type(error).__name__,
                )
                raise ReportGenerationFailure("report_generation_failed") from error
            finally:
                span.set_attribute(
                    "report.duration_ms",
                    round((time.perf_counter() - started) * 1000),
                )

    async def _delete_unpublished(
        self,
        claim: ReportJobClaim,
        artifacts: dict[str, Any],
    ) -> None:
        for artifact in artifacts.values():
            if not isinstance(artifact, dict):
                continue
            key = artifact.get("storage_key")
            if not isinstance(key, str):
                continue
            try:
                await self._storage.delete(key)
            except DocumentStorageError as error:
                logger.error(
                    "Unpublished report export cleanup failed (report_id=%s, cause_type=%s)",
                    claim.report_id,
                    type(error).__name__,
                )

    async def _load_research(
        self,
        claim: ReportJobClaim,
    ) -> tuple[str, list[ToolExecutionRecord]]:
        async with self._database.session_factory() as session:
            conversation = await session.scalar(
                select(ConversationSession).where(
                    ConversationSession.id == claim.conversation_id,
                    ConversationSession.workspace_id == claim.workspace_id,
                    ConversationSession.deleted_at.is_(None),
                )
            )
            if conversation is None:
                raise ReportEvidenceError("The source conversation is unavailable.")
            message = await session.scalar(
                select(ChatMessage).where(
                    ChatMessage.id == claim.source_answer_message_id,
                    ChatMessage.workspace_id == claim.workspace_id,
                    ChatMessage.conversation_session_id == claim.conversation_id,
                    ChatMessage.role == "assistant",
                    ChatMessage.message_metadata["research_message_kind"].as_string()
                    == "assistant_final",
                )
            )
            if message is None:
                raise ReportEvidenceError("The snapshotted research answer is unavailable.")
            execution_ids = claim.source_tool_execution_ids
            execution_rows = await session.scalars(
                select(ToolExecution)
                .where(
                    ToolExecution.id.in_(execution_ids),
                    ToolExecution.workspace_id == claim.workspace_id,
                    ToolExecution.conversation_session_id == claim.conversation_id,
                )
                .order_by(ToolExecution.created_at, ToolExecution.id)
                .limit(500)
            )
            rows = list(execution_rows)
            if len(rows) != len(execution_ids):
                raise ReportEvidenceError("Snapshotted research evidence is unavailable.")
            executions = [
                ToolExecutionRecord.model_validate(item.result_json)
                for item in rows
                if item.result_json is not None
            ]
            return message.content, executions

    async def _record_failure(
        self,
        claim: ReportJobClaim,
        failure_code: str,
        *,
        retryable: bool,
    ) -> None:
        async with self._database.session_factory() as session:
            await self._repository.fail(
                session,
                workspace_id=claim.workspace_id,
                report_id=claim.report_id,
                attempt_count=claim.attempt_count,
                failure_code=failure_code,
                retryable=retryable,
                max_attempts=self._max_attempts,
            )


async def _bytes(content: bytes) -> AsyncIterator[bytes]:
    buffer = BytesIO(content)
    while chunk := buffer.read(1024 * 1024):
        yield chunk
