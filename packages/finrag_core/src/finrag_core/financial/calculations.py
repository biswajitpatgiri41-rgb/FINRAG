"""Deterministic calculations over normalized, provenance-bearing observations."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

from finrag_core.financial.arithmetic import divide_values, percent_change, percent_ratio
from finrag_core.schemas.financial import (
    AccountingBasis,
    CalculationStatus,
    FinancialCalculationAudit,
    FinancialCalculationInput,
    FinancialCalculationResult,
    FinancialMetric,
    FinancialUnit,
    NormalizedFinancialObservation,
    PeriodType,
)


def _snapshot(
    observation: NormalizedFinancialObservation,
) -> FinancialCalculationInput:
    return FinancialCalculationInput(
        observation_id=observation.id,
        company=observation.company,
        period=observation.period,
        metric=observation.metric,
        reported_value=observation.reported_value,
        reported_unit=observation.reported_unit,
        value=observation.value,
        unit=observation.unit,
        unit_scale=observation.unit_scale,
        currency=observation.currency,
        accounting_basis=observation.accounting_basis,
        source=observation.source,
    )


def _audit(
    formula: str, observations: Iterable[NormalizedFinancialObservation | None]
) -> FinancialCalculationAudit:
    return FinancialCalculationAudit(
        formula=formula,
        inputs=[_snapshot(item) for item in observations if item is not None],
    )


def _present(
    observations: Iterable[NormalizedFinancialObservation | None],
) -> list[NormalizedFinancialObservation]:
    return [item for item in observations if item is not None]


def _validate_context(
    observations: list[NormalizedFinancialObservation],
    *,
    require_same_period: bool = True,
) -> AccountingBasis | None:
    if not observations:
        return None
    workspace_id = observations[0].company.workspace_id
    if any(item.company.workspace_id != workspace_id for item in observations[1:]):
        raise ValueError("A calculation cannot combine observations from different workspaces.")
    company_id = observations[0].company.id
    if any(item.company.id != company_id for item in observations[1:]):
        raise ValueError("A calculation cannot combine observations from different companies.")
    if require_same_period and any(
        item.period != observations[0].period for item in observations[1:]
    ):
        raise ValueError("A calculation requires observations from the same fiscal period.")
    bases = {item.accounting_basis for item in observations}
    if AccountingBasis.UNSPECIFIED in bases:
        raise ValueError("Calculations require an explicitly identified accounting basis.")
    if len(bases) != 1:
        raise ValueError("Consolidated and standalone observations cannot be combined.")
    return observations[0].accounting_basis


def _validate_metric(
    observation: NormalizedFinancialObservation | None,
    expected: FinancialMetric,
    label: str,
) -> None:
    if observation is not None and observation.metric != expected:
        raise ValueError(f"{label} must be a {expected.value} observation.")


def _validate_money(
    observations: list[NormalizedFinancialObservation],
) -> str | None:
    if not observations:
        return None
    if any(item.unit != FinancialUnit.CURRENCY for item in observations):
        raise ValueError("Financial amount calculations require currency-denominated inputs.")
    currencies = {item.currency for item in observations}
    if None in currencies:
        raise ValueError("Financial amount calculations require an identified currency.")
    if len(currencies) != 1:
        raise ValueError("Different currencies cannot be compared without an explicit conversion.")
    return observations[0].currency


def _validate_return_periods(
    net_profit: NormalizedFinancialObservation | None,
    balance: NormalizedFinancialObservation | None,
) -> None:
    if net_profit is None or balance is None:
        return
    if (
        balance.period.period_type != PeriodType.INSTANT
        or balance.period.start_date != balance.period.end_date
        or balance.period.end_date != net_profit.period.end_date
        or balance.period.fiscal_year != net_profit.period.fiscal_year
    ):
        raise ValueError(
            "ROE/ROA require an explicit fiscal-period net profit and a balance observation "
            "at that same period end."
        )


def _calculation_result(
    *,
    metric: FinancialMetric,
    value: Decimal | None,
    unit: FinancialUnit,
    status: CalculationStatus,
    reason: str | None,
    formula: str,
    observations: Iterable[NormalizedFinancialObservation | None],
    basis: AccountingBasis | None = None,
    company: NormalizedFinancialObservation | None = None,
    period: NormalizedFinancialObservation | None = None,
) -> FinancialCalculationResult:
    supplied = _present(observations)
    return FinancialCalculationResult(
        metric=metric,
        value=value,
        unit=unit,
        status=status,
        reason=reason,
        company=company.company if company is not None else None,
        period=period.period if period is not None else None,
        accounting_basis=basis,
        audit=_audit(formula, supplied),
    )


def calculate_margin(
    metric: FinancialMetric,
    numerator: NormalizedFinancialObservation | None,
    revenue: NormalizedFinancialObservation | None,
) -> FinancialCalculationResult:
    """Calculate an income-statement margin as a percentage of revenue."""
    expected_numerators = {
        FinancialMetric.OPERATING_MARGIN: FinancialMetric.OPERATING_INCOME,
        FinancialMetric.NET_PROFIT_MARGIN: FinancialMetric.NET_PROFIT,
        FinancialMetric.EBITDA_MARGIN: FinancialMetric.EBITDA,
    }
    if metric not in expected_numerators:
        raise ValueError(f"{metric.value} is not a supported margin.")
    _validate_metric(numerator, expected_numerators[metric], "Numerator")
    _validate_metric(revenue, FinancialMetric.REVENUE, "Denominator")
    observations = [item for item in (numerator, revenue) if item is not None]
    basis = _validate_context(observations)
    _validate_money(observations)
    formula = f"{expected_numerators[metric].value} / revenue * 100"

    missing = [
        label
        for label, observation in (("numerator", numerator), ("revenue", revenue))
        if observation is None or observation.value is None
    ]
    if missing:
        return _calculation_result(
            metric=metric,
            value=None,
            unit=FinancialUnit.PERCENT,
            status=CalculationStatus.MISSING_DATA,
            reason=f"Missing {', '.join(missing)} financial value(s); no zero was substituted.",
            formula=formula,
            observations=(numerator, revenue),
            basis=basis,
            company=numerator or revenue,
            period=numerator or revenue,
        )
    if numerator is None or revenue is None or numerator.value is None or revenue.value is None:
        raise RuntimeError("Missing-margin validation did not detect an absent input.")
    if revenue.value == 0:
        return _calculation_result(
            metric=metric,
            value=None,
            unit=FinancialUnit.PERCENT,
            status=CalculationStatus.UNDEFINED,
            reason="Revenue denominator is zero.",
            formula=formula,
            observations=(numerator, revenue),
            basis=basis,
            company=numerator,
            period=numerator,
        )
    return _calculation_result(
        metric=metric,
        value=percent_ratio(numerator.value, revenue.value),
        unit=FinancialUnit.PERCENT,
        status=CalculationStatus.CALCULATED,
        reason=None,
        formula=formula,
        observations=(numerator, revenue),
        basis=basis,
        company=numerator,
        period=numerator,
    )


def calculate_ratio(
    metric: FinancialMetric,
    numerator: NormalizedFinancialObservation | None,
    denominator: NormalizedFinancialObservation | None,
) -> FinancialCalculationResult:
    """Calculate a financial ratio from same-period amounts in one currency."""
    expected_inputs = {
        FinancialMetric.CURRENT_RATIO: (
            FinancialMetric.CURRENT_ASSETS,
            FinancialMetric.CURRENT_LIABILITIES,
        ),
        FinancialMetric.DEBT_TO_EQUITY_RATIO: (
            FinancialMetric.TOTAL_DEBT,
            FinancialMetric.TOTAL_EQUITY,
        ),
        FinancialMetric.RETURN_ON_EQUITY: (
            FinancialMetric.NET_PROFIT,
            FinancialMetric.TOTAL_EQUITY,
        ),
        FinancialMetric.RETURN_ON_ASSETS: (
            FinancialMetric.NET_PROFIT,
            FinancialMetric.TOTAL_ASSETS,
        ),
    }
    if metric not in expected_inputs:
        raise ValueError(f"{metric.value} is not a supported derived ratio.")
    numerator_metric, denominator_metric = expected_inputs[metric]
    _validate_metric(numerator, numerator_metric, "Numerator")
    _validate_metric(denominator, denominator_metric, "Denominator")
    observations = [item for item in (numerator, denominator) if item is not None]
    percentage = metric in {
        FinancialMetric.RETURN_ON_EQUITY,
        FinancialMetric.RETURN_ON_ASSETS,
    }
    basis = _validate_context(observations, require_same_period=not percentage)
    _validate_money(observations)
    if percentage:
        _validate_return_periods(numerator, denominator)
    unit = FinancialUnit.PERCENT if percentage else FinancialUnit.RATIO
    formula = f"{numerator_metric.value} / {denominator_metric.value}"
    if percentage:
        formula += " * 100"

    missing = [
        label
        for label, observation in (("numerator", numerator), ("denominator", denominator))
        if observation is None or observation.value is None
    ]
    if missing:
        return _calculation_result(
            metric=metric,
            value=None,
            unit=unit,
            status=CalculationStatus.MISSING_DATA,
            reason=f"Missing {', '.join(missing)} financial value(s); no zero was substituted.",
            formula=formula,
            observations=(numerator, denominator),
            basis=basis,
            company=numerator or denominator,
            period=numerator or denominator,
        )
    if (
        numerator is None
        or denominator is None
        or numerator.value is None
        or denominator.value is None
    ):
        raise RuntimeError("Missing-ratio validation did not detect an absent input.")
    if denominator.value == 0:
        return _calculation_result(
            metric=metric,
            value=None,
            unit=unit,
            status=CalculationStatus.UNDEFINED,
            reason=f"{denominator_metric.value} denominator is zero.",
            formula=formula,
            observations=(numerator, denominator),
            basis=basis,
            company=numerator,
            period=numerator,
        )
    if percentage:
        value = percent_ratio(numerator.value, denominator.value)
    else:
        value = divide_values(numerator.value, denominator.value)
    return _calculation_result(
        metric=metric,
        value=value,
        unit=unit,
        status=CalculationStatus.CALCULATED,
        reason=None,
        formula=formula,
        observations=(numerator, denominator),
        basis=basis,
        company=numerator,
        period=numerator,
    )


def calculate_revenue_growth(
    current: NormalizedFinancialObservation,
    previous: NormalizedFinancialObservation,
) -> FinancialCalculationResult:
    """Calculate YoY revenue growth after validating fiscal and accounting context."""
    _validate_metric(current, FinancialMetric.REVENUE, "Current observation")
    _validate_metric(previous, FinancialMetric.REVENUE, "Previous observation")
    basis = _validate_context([current, previous], require_same_period=False)
    _validate_money([current, previous])
    if current.period.period_type != previous.period.period_type:
        raise ValueError("Year-over-year periods must have the same fiscal period type.")
    if current.period.fiscal_quarter != previous.period.fiscal_quarter:
        raise ValueError("Year-over-year quarterly comparisons must use the same fiscal quarter.")
    if current.period.fiscal_year != previous.period.fiscal_year + 1:
        raise ValueError("Revenue growth requires consecutive, explicitly labeled fiscal years.")
    current_days = (current.period.end_date - current.period.start_date).days
    previous_days = (previous.period.end_date - previous.period.start_date).days
    if abs(current_days - previous_days) > 7:
        raise ValueError("Year-over-year fiscal periods have materially different durations.")
    if current.period.end_date <= previous.period.end_date:
        raise ValueError("Current fiscal period must end after the previous period.")

    formula = "(current_revenue - prior_revenue) / prior_revenue * 100"
    if current.value is None or previous.value is None:
        return _calculation_result(
            metric=FinancialMetric.REVENUE_GROWTH,
            value=None,
            unit=FinancialUnit.PERCENT,
            status=CalculationStatus.MISSING_DATA,
            reason="A revenue value is missing; no zero was substituted.",
            formula=formula,
            observations=(previous, current),
            basis=basis,
            company=current,
            period=current,
        )
    if previous.value == 0:
        return _calculation_result(
            metric=FinancialMetric.REVENUE_GROWTH,
            value=None,
            unit=FinancialUnit.PERCENT,
            status=CalculationStatus.UNDEFINED,
            reason="Previous-period revenue denominator is zero.",
            formula=formula,
            observations=(previous, current),
            basis=basis,
            company=current,
            period=current,
        )
    return _calculation_result(
        metric=FinancialMetric.REVENUE_GROWTH,
        value=percent_change(current.value, previous.value),
        unit=FinancialUnit.PERCENT,
        status=CalculationStatus.CALCULATED,
        reason=None,
        formula=formula,
        observations=(previous, current),
        basis=basis,
        company=current,
        period=current,
    )
