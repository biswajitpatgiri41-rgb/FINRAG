"""Named deterministic margin and balance-sheet ratio calculations."""

from finrag_core.financial.calculations import calculate_margin, calculate_ratio
from finrag_core.schemas.financial import (
    FinancialCalculationResult,
    FinancialMetric,
    NormalizedFinancialObservation,
)


def calculate_operating_margin(
    operating_income: NormalizedFinancialObservation | None,
    revenue: NormalizedFinancialObservation | None,
) -> FinancialCalculationResult:
    return calculate_margin(FinancialMetric.OPERATING_MARGIN, operating_income, revenue)


def calculate_net_profit_margin(
    net_profit: NormalizedFinancialObservation | None,
    revenue: NormalizedFinancialObservation | None,
) -> FinancialCalculationResult:
    return calculate_margin(FinancialMetric.NET_PROFIT_MARGIN, net_profit, revenue)


def calculate_ebitda_margin(
    ebitda: NormalizedFinancialObservation | None,
    revenue: NormalizedFinancialObservation | None,
) -> FinancialCalculationResult:
    return calculate_margin(FinancialMetric.EBITDA_MARGIN, ebitda, revenue)


def calculate_current_ratio(
    current_assets: NormalizedFinancialObservation | None,
    current_liabilities: NormalizedFinancialObservation | None,
) -> FinancialCalculationResult:
    return calculate_ratio(FinancialMetric.CURRENT_RATIO, current_assets, current_liabilities)


def calculate_debt_to_equity(
    total_debt: NormalizedFinancialObservation | None,
    total_equity: NormalizedFinancialObservation | None,
) -> FinancialCalculationResult:
    return calculate_ratio(FinancialMetric.DEBT_TO_EQUITY_RATIO, total_debt, total_equity)


def calculate_return_on_equity(
    net_profit: NormalizedFinancialObservation | None,
    total_equity: NormalizedFinancialObservation | None,
) -> FinancialCalculationResult:
    return calculate_ratio(FinancialMetric.RETURN_ON_EQUITY, net_profit, total_equity)


def calculate_return_on_assets(
    net_profit: NormalizedFinancialObservation | None,
    total_assets: NormalizedFinancialObservation | None,
) -> FinancialCalculationResult:
    return calculate_ratio(FinancialMetric.RETURN_ON_ASSETS, net_profit, total_assets)
