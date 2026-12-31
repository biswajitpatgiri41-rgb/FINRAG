"""Persistence operations for asynchronous report generation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.persistence.base import utc_now
from finrag_core.persistence.models import ResearchReport
from finrag_core.reports.schemas import ReportCreateOptions


@dataclass(frozen=True)
class ReportJobClaim:
    report_id: UUID
    workspace_id: UUID
    conversation_id: UUID
    source_answer_message_id: UUID
    source_tool_execution_ids: tuple[UUID, ...]
    request_json: dict[str, Any]
    attempt_count: int
    exhausted: bool = False


class ReportRepository:
    async def create(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        conversation_id: UUID,
        source_answer_message_id: UUID,
        source_tool_execution_ids: list[UUID],
        user_id: UUID,
        options: ReportCreateOptions,
    ) -> ResearchReport:
        report = ResearchReport(
            id=uuid4(),
            workspace_id=workspace_id,
            conversation_id=conversation_id,
            source_answer_message_id=source_answer_message_id,
            source_tool_execution_ids=[str(item) for item in source_tool_execution_ids],
            created_by_user_id=user_id,
            title=options.title,
            report_type=options.report_type.value,
            request_json=options.model_dump(mode="json"),
        )
        session.add(report)
        await session.commit()
        await session.refresh(report)
        return report

    async def get(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        report_id: UUID,
        for_update: bool = False,
    ) -> ResearchReport | None:
        statement = select(ResearchReport).where(
            ResearchReport.workspace_id == workspace_id,
            ResearchReport.id == report_id,
        )
        if for_update:
            statement = statement.with_for_update()
        return await session.scalar(statement)

    async def list_for_workspace(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        limit: int,
        offset: int,
    ) -> list[ResearchReport]:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        if offset < 0:
            raise ValueError("offset cannot be negative")
        result = await session.scalars(
            select(ResearchReport)
            .where(ResearchReport.workspace_id == workspace_id)
            .order_by(ResearchReport.created_at.desc(), ResearchReport.id)
            .limit(limit)
            .offset(offset)
        )
        return list(result)

    async def retry(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        report_id: UUID,
    ) -> ResearchReport | None:
        report = await self.get(
            session,
            workspace_id=workspace_id,
            report_id=report_id,
            for_update=True,
        )
        if report is None:
            return None
        if report.status != "failed":
            raise ValueError("Only failed reports can be retried.")
        report.status = "queued"
        report.attempt_count = 0
        report.failure_code = None
        report.dead_lettered_at = None
        report.started_at = None
        report.lease_expires_at = None
        report.available_at = utc_now()
        await session.commit()
        await session.refresh(report)
        return report

    async def claim_next(
        self,
        session: AsyncSession,
        *,
        lease_seconds: int = 900,
        max_attempts: int = 3,
    ) -> ReportJobClaim | None:
        now = utc_now()
        statement = (
            select(ResearchReport)
            .where(
                or_(
                    and_(
                        ResearchReport.status == "queued",
                        ResearchReport.available_at <= now,
                    ),
                    and_(
                        ResearchReport.status == "running",
                        ResearchReport.lease_expires_at <= now,
                    ),
                )
            )
            .order_by(ResearchReport.available_at, ResearchReport.created_at, ResearchReport.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        report = await session.scalar(statement)
        if report is None:
            return None
        if report.attempt_count >= max_attempts:
            report.status = "failed"
            report.failure_code = "report_attempts_exhausted"
            report.dead_lettered_at = now
            report.lease_expires_at = None
            await session.commit()
            return ReportJobClaim(
                report_id=report.id,
                workspace_id=report.workspace_id,
                conversation_id=report.conversation_id,
                source_answer_message_id=report.source_answer_message_id,
                source_tool_execution_ids=(),
                request_json={},
                attempt_count=report.attempt_count,
                exhausted=True,
            )
        report.status = "running"
        report.attempt_count += 1
        report.started_at = now
        report.lease_expires_at = now + timedelta(seconds=lease_seconds)
        report.failure_code = None
        await session.commit()
        return ReportJobClaim(
            report_id=report.id,
            workspace_id=report.workspace_id,
            conversation_id=report.conversation_id,
            source_answer_message_id=report.source_answer_message_id,
            source_tool_execution_ids=tuple(
                UUID(item) for item in report.source_tool_execution_ids
            ),
            request_json=dict(report.request_json),
            attempt_count=report.attempt_count,
        )

    async def complete(
        self,
        session: AsyncSession,
        *,
        report_id: UUID,
        attempt_count: int,
        artifact_metadata: dict[str, Any],
    ) -> bool:
        report = await session.scalar(
            select(ResearchReport).where(ResearchReport.id == report_id).with_for_update()
        )
        if report is None:
            raise LookupError("Report job disappeared before completion.")
        if report.status != "running" or report.attempt_count != attempt_count:
            return False
        report.status = "completed"
        report.generated_at = utc_now()
        report.failure_code = None
        report.lease_expires_at = None
        report.dead_lettered_at = None
        report.artifact_metadata = artifact_metadata
        await session.commit()
        return True

    async def fail(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        report_id: UUID,
        attempt_count: int,
        failure_code: str,
        retryable: bool,
        max_attempts: int = 3,
    ) -> bool:
        report = await self.get(
            session,
            workspace_id=workspace_id,
            report_id=report_id,
            for_update=True,
        )
        if report is None:
            raise LookupError("Report job disappeared before failure was recorded.")
        if report.status != "running" or report.attempt_count != attempt_count:
            return False
        now = utc_now()
        report.failure_code = failure_code[:80]
        report.lease_expires_at = None
        if retryable and attempt_count < max_attempts:
            report.status = "queued"
            report.available_at = now + timedelta(seconds=15 * (2 ** (attempt_count - 1)))
        else:
            report.status = "failed"
            report.dead_lettered_at = now
        await session.commit()
        return True
