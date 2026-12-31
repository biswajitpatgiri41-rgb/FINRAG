"""Workspace-scoped access to persisted, provenance-bearing financial observations."""

from __future__ import annotations

import json
from datetime import date
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.financial.normalization import normalize_observation
from finrag_core.persistence.models import (
    Company,
    FinancialObservation,
    FinancialPeriod,
)
from finrag_core.persistence.models import FinancialMetric as StoredFinancialMetric
from finrag_core.schemas.financial import (
    AccountingBasis,
    CompanyIdentity,
    FinancialMetric,
    FinancialObservationInput,
    FinancialProvenance,
    FiscalPeriod,
    NormalizedFinancialObservation,
    PeriodType,
)


async def search_financial_observations(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    company_query: str,
    metrics: list[FinancialMetric],
    fiscal_year: int | None,
    fiscal_quarter: int | None,
    limit: int,
) -> list[NormalizedFinancialObservation]:
    if not company_query.strip():
        raise ValueError("An exact company name or ticker is required.")
    if not metrics or not 1 <= limit <= 100:
        raise ValueError("Financial observation search limits are invalid.")

    company_key = company_query.strip().casefold()
    statement = (
        select(FinancialObservation, Company, FinancialPeriod, StoredFinancialMetric)
        .join(
            Company,
            (Company.workspace_id == FinancialObservation.workspace_id)
            & (Company.id == FinancialObservation.company_id),
        )
        .join(
            FinancialPeriod,
            (FinancialPeriod.workspace_id == FinancialObservation.workspace_id)
            & (FinancialPeriod.id == FinancialObservation.financial_period_id),
        )
        .join(
            StoredFinancialMetric,
            (StoredFinancialMetric.workspace_id == FinancialObservation.workspace_id)
            & (StoredFinancialMetric.id == FinancialObservation.financial_metric_id),
        )
        .where(
            FinancialObservation.workspace_id == workspace_id,
            StoredFinancialMetric.key.in_([metric.value for metric in metrics]),
            or_(
                func.lower(Company.name) == company_key,
                func.upper(Company.ticker) == company_query.strip().upper(),
            ),
        )
        .order_by(
            FinancialPeriod.fiscal_year,
            FinancialPeriod.fiscal_quarter,
            StoredFinancialMetric.key,
            FinancialObservation.id,
        )
        .limit(limit)
    )
    if fiscal_year is not None:
        statement = statement.where(FinancialPeriod.fiscal_year == fiscal_year)
    if fiscal_quarter is not None:
        statement = statement.where(FinancialPeriod.fiscal_quarter == fiscal_quarter)

    rows = (await session.execute(statement)).all()
    return [
        _normalize_stored_observation(observation, company, period, metric)
        for observation, company, period, metric in rows
        if observation.source_reference
    ]


async def load_financial_observations(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    observation_ids: list[UUID],
) -> list[NormalizedFinancialObservation]:
    if not observation_ids or len(set(observation_ids)) != len(observation_ids):
        raise ValueError("Observation IDs must be non-empty and unique.")
    statement = (
        select(FinancialObservation, Company, FinancialPeriod, StoredFinancialMetric)
        .join(
            Company,
            (Company.workspace_id == FinancialObservation.workspace_id)
            & (Company.id == FinancialObservation.company_id),
        )
        .join(
            FinancialPeriod,
            (FinancialPeriod.workspace_id == FinancialObservation.workspace_id)
            & (FinancialPeriod.id == FinancialObservation.financial_period_id),
        )
        .join(
            StoredFinancialMetric,
            (StoredFinancialMetric.workspace_id == FinancialObservation.workspace_id)
            & (StoredFinancialMetric.id == FinancialObservation.financial_metric_id),
        )
        .where(
            FinancialObservation.workspace_id == workspace_id,
            FinancialObservation.id.in_(observation_ids),
            FinancialObservation.source_reference.is_not(None),
        )
    )
    rows = (await session.execute(statement)).all()
    by_id = {
        observation.id: _normalize_stored_observation(observation, company, period, metric)
        for observation, company, period, metric in rows
    }
    if set(by_id) != set(observation_ids):
        raise ValueError("A financial observation is missing, unprovenanced, or inaccessible.")
    return [by_id[identifier] for identifier in observation_ids]


def _normalize_stored_observation(
    observation: FinancialObservation,
    company: Company,
    period: FinancialPeriod,
    metric: StoredFinancialMetric,
) -> NormalizedFinancialObservation:
    source_reference = observation.source_reference
    if not source_reference:
        raise ValueError("Financial observations without source provenance cannot be used.")
    try:
        parsed_source = json.loads(source_reference)
    except json.JSONDecodeError:
        parsed_source = None
    if isinstance(parsed_source, dict):
        source = FinancialProvenance.model_validate(parsed_source)
    else:
        source = FinancialProvenance(source_reference=source_reference)

    try:
        accounting_basis = AccountingBasis(observation.dimension_key.casefold())
    except ValueError:
        accounting_basis = AccountingBasis.UNSPECIFIED

    return normalize_observation(
        FinancialObservationInput(
            id=observation.id,
            company=CompanyIdentity(
                id=company.id,
                workspace_id=company.workspace_id,
                name=company.name,
                ticker=company.ticker,
                exchange=company.exchange,
                country_code=company.country_code,
            ),
            period=FiscalPeriod(
                period_type=PeriodType(period.period_type),
                fiscal_year=period.fiscal_year,
                fiscal_quarter=period.fiscal_quarter,
                start_date=date.fromisoformat(period.period_start.isoformat()),
                end_date=date.fromisoformat(period.period_end.isoformat()),
            ),
            metric=FinancialMetric(metric.key),
            value=observation.value,
            unit=metric.unit,
            currency=observation.currency,
            accounting_basis=accounting_basis,
            source=source,
        )
    )
