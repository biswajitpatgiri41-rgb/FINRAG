"""Workspace-scoped persisted model usage aggregates."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, func, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.persistence.models import ModelUsage


class ModelUsageBucket(BaseModel):
    provider: str
    model: str
    currency: str | None
    request_count: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    unpriced_request_count: int = Field(ge=0)
    cost_total: Decimal | None
    average_latency_ms: Decimal | None
    pricing_status: Literal["known", "free", "unknown"]

    model_config = ConfigDict(extra="forbid", frozen=True)


class SessionUsageBucket(BaseModel):
    conversation_session_id: UUID
    currency: str | None
    request_count: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    unpriced_request_count: int = Field(ge=0)
    cost_total: Decimal | None
    pricing_status: Literal["known", "free", "unknown"]

    model_config = ConfigDict(extra="forbid", frozen=True)


class WorkspaceUsageSummary(BaseModel):
    workspace_id: UUID
    since: datetime
    request_count: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    unpriced_request_count: int = Field(ge=0)
    cost_total: Decimal | None
    currency: str | None
    pricing_status: Literal["known", "free", "unknown", "partial", "mixed_currency", "no_usage"]
    by_model: list[ModelUsageBucket]
    by_session: list[SessionUsageBucket]

    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelUsageRepository:
    async def summarize(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        since: datetime,
        limit: int = 200,
    ) -> WorkspaceUsageSummary:
        if since.tzinfo is None or since.utcoffset() is None:
            raise ValueError("since must be timezone-aware")
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        totals_result = await session.execute(
            select(
                func.count(ModelUsage.id).label("request_count"),
                func.coalesce(func.sum(ModelUsage.input_tokens), 0).label("input_tokens"),
                func.coalesce(func.sum(ModelUsage.output_tokens), 0).label("output_tokens"),
                func.coalesce(func.sum(case((ModelUsage.cost.is_(None), 1), else_=0)), 0).label(
                    "unpriced_count"
                ),
                func.sum(ModelUsage.cost).label("cost_total"),
            ).where(
                ModelUsage.workspace_id == workspace_id,
                ModelUsage.created_at >= since,
            )
        )
        totals = totals_result.one()._mapping
        currency_result = await session.scalars(
            select(ModelUsage.cost_currency)
            .where(
                ModelUsage.workspace_id == workspace_id,
                ModelUsage.created_at >= since,
                ModelUsage.cost.is_not(None),
            )
            .distinct()
        )
        currencies = set(currency_result.all())
        by_model_rows = (
            await session.execute(
                self._aggregate_statement(workspace_id, since, by_session=False, limit=limit)
            )
        ).mappings()
        by_session_rows = (
            await session.execute(
                self._aggregate_statement(workspace_id, since, by_session=True, limit=limit)
            )
        ).mappings()
        by_model = [self._model_bucket(row) for row in by_model_rows]
        by_session = [
            self._session_bucket(row)
            for row in by_session_rows
            if row.conversation_session_id is not None
        ]
        request_count = int(totals["request_count"] or 0)
        if not request_count:
            return WorkspaceUsageSummary(
                workspace_id=workspace_id,
                since=since,
                request_count=0,
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
                unpriced_request_count=0,
                cost_total=None,
                currency=None,
                pricing_status="no_usage",
                by_model=[],
                by_session=[],
            )
        input_tokens = int(totals["input_tokens"] or 0)
        output_tokens = int(totals["output_tokens"] or 0)
        unknown_count = int(totals["unpriced_count"] or 0)
        if len(currencies) > 1:
            pricing_status: Literal[
                "known", "free", "unknown", "partial", "mixed_currency", "no_usage"
            ] = "mixed_currency"
        elif unknown_count == request_count:
            pricing_status = "unknown"
        elif unknown_count:
            pricing_status = "partial"
        else:
            pricing_status = "free" if totals["cost_total"] == 0 else "known"
        cost_total = totals["cost_total"] if unknown_count == 0 and len(currencies) == 1 else None
        return WorkspaceUsageSummary(
            workspace_id=workspace_id,
            since=since,
            request_count=request_count,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=input_tokens + output_tokens,
            unpriced_request_count=unknown_count,
            cost_total=cost_total,
            currency=next(iter(currencies)) if len(currencies) == 1 else None,
            pricing_status=pricing_status,
            by_model=by_model,
            by_session=by_session,
        )

    @staticmethod
    def _aggregate_statement(
        workspace_id: UUID,
        since: datetime,
        *,
        by_session: bool,
        limit: int,
    ):
        grouped_columns = (
            [ModelUsage.conversation_session_id, ModelUsage.cost_currency]
            if by_session
            else [
                ModelUsage.provider_name,
                ModelUsage.model_name,
                ModelUsage.cost_currency,
            ]
        )
        statement = (
            select(
                *grouped_columns,
                func.count(ModelUsage.id).label("request_count"),
                func.sum(ModelUsage.input_tokens).label("input_tokens"),
                func.sum(ModelUsage.output_tokens).label("output_tokens"),
                func.sum(case((ModelUsage.cost.is_(None), 1), else_=0)).label("unpriced_count"),
                func.sum(ModelUsage.cost).label("cost_total"),
                func.avg(ModelUsage.latency_ms).label("average_latency_ms"),
            )
            .where(
                ModelUsage.workspace_id == workspace_id,
                ModelUsage.created_at >= since,
            )
            .group_by(*grouped_columns)
            .order_by(func.count(ModelUsage.id).desc())
            .limit(limit)
        )
        return statement

    @staticmethod
    def _model_bucket(values: RowMapping) -> ModelUsageBucket:
        unpriced = int(values["unpriced_count"] or 0)
        cost = values["cost_total"]
        return ModelUsageBucket(
            provider=values["provider_name"],
            model=values["model_name"],
            currency=values["cost_currency"],
            request_count=int(values["request_count"] or 0),
            input_tokens=int(values["input_tokens"] or 0),
            output_tokens=int(values["output_tokens"] or 0),
            unpriced_request_count=unpriced,
            cost_total=None if unpriced else (cost or Decimal(0)),
            average_latency_ms=values["average_latency_ms"],
            pricing_status=("unknown" if unpriced else ("free" if cost == 0 else "known")),
        )

    @staticmethod
    def _session_bucket(values: RowMapping) -> SessionUsageBucket:
        unpriced = int(values["unpriced_count"] or 0)
        cost = values["cost_total"]
        return SessionUsageBucket(
            conversation_session_id=values["conversation_session_id"],
            currency=values["cost_currency"],
            request_count=int(values["request_count"] or 0),
            input_tokens=int(values["input_tokens"] or 0),
            output_tokens=int(values["output_tokens"] or 0),
            unpriced_request_count=unpriced,
            cost_total=None if unpriced else (cost or Decimal(0)),
            pricing_status=("unknown" if unpriced else ("free" if cost == 0 else "known")),
        )
