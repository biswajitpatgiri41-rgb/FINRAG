"""Fiscal-year trend analysis and company comparisons over normalized observations."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise

from finrag_core.financial.arithmetic import difference as decimal_difference
from finrag_core.financial.arithmetic import percent_change
from finrag_core.financial.calculations import (
    _audit,
    _validate_context,
    _validate_money,
)
from finrag_core.schemas.financial import (
    AccountingBasis,
    CalculationStatus,
    CompanyComparison,
    FinancialPeriodComparison,
    FinancialTrend,
    FinancialUnit,
    NormalizedFinancialObservation,
    YearOverYearChange,
)


def _validate_same_observed_metric(
    observations: Sequence[NormalizedFinancialObservation],
) -> tuple[AccountingBasis, FinancialUnit, str | None]:
    first = observations[0]
    if any(item.metric != first.metric for item in observations[1:]):
        raise ValueError("Financial comparisons require observations for the same metric.")
    if any(item.company.id != first.company.id for item in observations[1:]):
        raise ValueError("A trend cannot combine observations from different companies.")
    basis = _validate_context(list(observations), require_same_period=False)
    if basis is None:
        raise ValueError("Financial comparisons require observations.")
    if any(item.unit != first.unit for item in observations[1:]):
        raise ValueError("Financial comparisons require compatible normalized units.")
    if first.unit in {FinancialUnit.CURRENCY, FinancialUnit.CURRENCY_PER_SHARE}:
        if first.unit == FinancialUnit.CURRENCY:
            _validate_money(list(observations))
        currencies = {item.currency for item in observations}
        if None in currencies or len(currencies) != 1:
            raise ValueError("Different or missing currencies cannot be compared.")
    elif any(item.currency is not None for item in observations):
        raise ValueError("Unitless financial metrics cannot carry a currency.")
    return basis, first.unit, first.currency


def year_over_year_change(
    current: NormalizedFinancialObservation,
    previous: NormalizedFinancialObservation,
) -> YearOverYearChange:
    """Compute a period-over-period percent change for one explicitly matched metric."""
    _validate_same_observed_metric([previous, current])
    if current.period.period_type != previous.period.period_type:
        raise ValueError("Year-over-year periods must have the same fiscal period type.")
    if current.period.fiscal_quarter != previous.period.fiscal_quarter:
        raise ValueError("Year-over-year quarterly comparisons must use the same fiscal quarter.")
    if current.period.fiscal_year != previous.period.fiscal_year + 1:
        raise ValueError("Year-over-year comparison requires consecutive fiscal-year labels.")
    current_days = (current.period.end_date - current.period.start_date).days
    previous_days = (previous.period.end_date - previous.period.start_date).days
    if abs(current_days - previous_days) > 7:
        raise ValueError("Year-over-year fiscal periods have materially different durations.")
    if current.period.end_date <= previous.period.end_date:
        raise ValueError("Current fiscal period must end after the previous period.")

    formula = "(current_value - prior_value) / prior_value * 100"
    audit = _audit(formula, (previous, current))
    if current.value is None or previous.value is None:
        return YearOverYearChange(
            metric=current.metric,
            previous_period=previous.period,
            current_period=current.period,
            percent_change=None,
            status=CalculationStatus.MISSING_DATA,
            reason="A financial value is missing; no zero was substituted.",
            audit=audit,
        )
    if previous.value == 0:
        return YearOverYearChange(
            metric=current.metric,
            previous_period=previous.period,
            current_period=current.period,
            percent_change=None,
            status=CalculationStatus.UNDEFINED,
            reason="Previous-period value denominator is zero.",
            audit=audit,
        )
    return YearOverYearChange(
        metric=current.metric,
        previous_period=previous.period,
        current_period=current.period,
        percent_change=percent_change(current.value, previous.value),
        status=CalculationStatus.CALCULATED,
        audit=audit,
    )


def compare_financial_periods(
    previous: NormalizedFinancialObservation,
    current: NormalizedFinancialObservation,
) -> FinancialPeriodComparison:
    """Compare two sourced periods without changing their units or accounting basis."""
    basis, unit, currency = _validate_same_observed_metric([previous, current])
    if current.period.period_type != previous.period.period_type:
        raise ValueError("Financial periods must have the same period type.")
    if current.period.end_date <= previous.period.end_date:
        raise ValueError("The current period must end after the previous period.")

    formula = (
        "current_value - previous_value; (current_value - previous_value) / previous_value * 100"
    )
    audit = _audit(formula, (previous, current))
    if previous.value is None or current.value is None:
        return FinancialPeriodComparison(
            company=current.company,
            metric=current.metric,
            previous_period=previous.period,
            current_period=current.period,
            accounting_basis=basis,
            unit=unit,
            currency=currency,
            difference=None,
            percent_change=None,
            status=CalculationStatus.MISSING_DATA,
            reason="A financial value is missing; no zero was substituted.",
            audit=audit,
        )

    difference = decimal_difference(current.value, previous.value)
    if previous.value == 0:
        return FinancialPeriodComparison(
            company=current.company,
            metric=current.metric,
            previous_period=previous.period,
            current_period=current.period,
            accounting_basis=basis,
            unit=unit,
            currency=currency,
            difference=difference,
            percent_change=None,
            status=CalculationStatus.UNDEFINED,
            reason="Previous-period value denominator is zero.",
            audit=audit,
        )
    return FinancialPeriodComparison(
        company=current.company,
        metric=current.metric,
        previous_period=previous.period,
        current_period=current.period,
        accounting_basis=basis,
        unit=unit,
        currency=currency,
        difference=difference,
        percent_change=percent_change(current.value, previous.value),
        status=CalculationStatus.CALCULATED,
        audit=audit,
    )


def analyze_trend(
    observations: Sequence[NormalizedFinancialObservation],
) -> FinancialTrend:
    """Order a single company/metric series and expose gaps rather than bridging them."""
    if not observations:
        raise ValueError("Trend analysis requires at least one financial observation.")
    ordered = sorted(observations, key=lambda item: item.period.fiscal_year)
    basis, unit, currency = _validate_same_observed_metric(ordered)
    first = ordered[0]
    if any(
        item.period.period_type != first.period.period_type
        or item.period.fiscal_quarter != first.period.fiscal_quarter
        for item in ordered[1:]
    ):
        raise ValueError("A trend requires the same fiscal period type and quarter.")
    fiscal_years = [item.period.fiscal_year for item in ordered]
    if len(fiscal_years) != len(set(fiscal_years)):
        raise ValueError("A trend cannot contain duplicate observations for a fiscal year.")

    changes: list[YearOverYearChange] = []
    for previous, current in pairwise(ordered):
        if current.period.fiscal_year != previous.period.fiscal_year + 1:
            changes.append(
                YearOverYearChange(
                    metric=current.metric,
                    previous_period=previous.period,
                    current_period=current.period,
                    percent_change=None,
                    status=CalculationStatus.MISSING_DATA,
                    reason=(
                        "Fiscal-year gap prevents a year-over-year calculation; "
                        "intervening values were not inferred."
                    ),
                    audit=_audit(
                        "(current_value - prior_value) / prior_value * 100",
                        (previous, current),
                    ),
                )
            )
        else:
            changes.append(year_over_year_change(current, previous))
    return FinancialTrend(
        company=first.company,
        metric=first.metric,
        accounting_basis=basis,
        unit=unit,
        currency=currency,
        observations=ordered,
        year_over_year_changes=changes,
    )


def compare_companies(
    left: NormalizedFinancialObservation,
    right: NormalizedFinancialObservation,
) -> CompanyComparison:
    """Compare one metric and fiscal-year label without implicit FX or basis mixing."""
    if left.company.workspace_id != right.company.workspace_id:
        raise ValueError("Company comparison cannot cross workspace boundaries.")
    if left.company.id == right.company.id:
        raise ValueError("Company comparison requires two distinct companies.")
    if left.metric != right.metric:
        raise ValueError("Company comparison requires observations for the same metric.")
    if left.period.period_type != right.period.period_type:
        raise ValueError("Company comparison requires the same fiscal period type.")
    if left.period.fiscal_year != right.period.fiscal_year:
        raise ValueError("Company comparison requires the same explicit fiscal-year label.")
    if left.period.fiscal_quarter != right.period.fiscal_quarter:
        raise ValueError("Company comparison requires the same fiscal quarter.")
    if (
        left.period.start_date != right.period.start_date
        or left.period.end_date != right.period.end_date
    ):
        raise ValueError(
            "Company fiscal periods have different actual dates; align reporting periods explicitly."
        )
    if left.unit != right.unit:
        raise ValueError("Company comparison requires compatible normalized units.")
    if (
        left.accounting_basis == AccountingBasis.UNSPECIFIED
        or right.accounting_basis == AccountingBasis.UNSPECIFIED
    ):
        raise ValueError("Company comparisons require explicitly identified accounting bases.")
    if left.accounting_basis != right.accounting_basis:
        raise ValueError("Consolidated and standalone observations cannot be compared.")

    currency = left.currency
    if left.unit in {FinancialUnit.CURRENCY, FinancialUnit.CURRENCY_PER_SHARE}:
        if not currency or not right.currency:
            raise ValueError("Company comparison requires identified currencies.")
        if currency != right.currency:
            raise ValueError(
                "Different currencies cannot be compared without an explicit conversion."
            )
    elif left.currency is not None or right.currency is not None:
        raise ValueError("Unitless financial metrics cannot carry a currency.")

    formula = "right_value - left_value"
    audit = _audit(formula, (left, right))
    if left.value is None or right.value is None:
        difference_value = None
        status = CalculationStatus.MISSING_DATA
        reason = "A company observation is missing; no zero was substituted."
    else:
        difference_value = decimal_difference(right.value, left.value)
        status = CalculationStatus.CALCULATED
        reason = None
    return CompanyComparison(
        left_company=left.company,
        right_company=right.company,
        metric=left.metric,
        left_period=left.period,
        right_period=right.period,
        accounting_basis=left.accounting_basis,
        unit=left.unit,
        currency=currency,
        difference=difference_value,
        status=status,
        reason=reason,
        audit=audit,
    )
