"""Definitions for reported financial metrics and deterministic formulas."""

from dataclasses import dataclass

from finrag_core.schemas.financial import FinancialMetric, FinancialUnit


@dataclass(frozen=True)
class MetricDefinition:
    metric: FinancialMetric
    unit: FinancialUnit
    inputs: tuple[FinancialMetric, ...] = ()
    formula: str | None = None
    derived: bool = False


METRIC_DEFINITIONS: dict[FinancialMetric, MetricDefinition] = {
    FinancialMetric.REVENUE: MetricDefinition(FinancialMetric.REVENUE, FinancialUnit.CURRENCY),
    FinancialMetric.REVENUE_GROWTH: MetricDefinition(
        FinancialMetric.REVENUE_GROWTH,
        FinancialUnit.PERCENT,
        (FinancialMetric.REVENUE,),
        "(current_revenue - prior_revenue) / prior_revenue * 100",
        True,
    ),
    FinancialMetric.OPERATING_INCOME: MetricDefinition(
        FinancialMetric.OPERATING_INCOME, FinancialUnit.CURRENCY
    ),
    FinancialMetric.OPERATING_MARGIN: MetricDefinition(
        FinancialMetric.OPERATING_MARGIN,
        FinancialUnit.PERCENT,
        (FinancialMetric.OPERATING_INCOME, FinancialMetric.REVENUE),
        "operating_income / revenue * 100",
        True,
    ),
    FinancialMetric.NET_PROFIT: MetricDefinition(
        FinancialMetric.NET_PROFIT, FinancialUnit.CURRENCY
    ),
    FinancialMetric.NET_PROFIT_MARGIN: MetricDefinition(
        FinancialMetric.NET_PROFIT_MARGIN,
        FinancialUnit.PERCENT,
        (FinancialMetric.NET_PROFIT, FinancialMetric.REVENUE),
        "net_profit / revenue * 100",
        True,
    ),
    FinancialMetric.EBITDA: MetricDefinition(FinancialMetric.EBITDA, FinancialUnit.CURRENCY),
    FinancialMetric.EBITDA_MARGIN: MetricDefinition(
        FinancialMetric.EBITDA_MARGIN,
        FinancialUnit.PERCENT,
        (FinancialMetric.EBITDA, FinancialMetric.REVENUE),
        "ebitda / revenue * 100",
        True,
    ),
    FinancialMetric.EARNINGS_PER_SHARE: MetricDefinition(
        FinancialMetric.EARNINGS_PER_SHARE, FinancialUnit.CURRENCY_PER_SHARE
    ),
    FinancialMetric.CURRENT_RATIO: MetricDefinition(
        FinancialMetric.CURRENT_RATIO,
        FinancialUnit.RATIO,
        (FinancialMetric.CURRENT_ASSETS, FinancialMetric.CURRENT_LIABILITIES),
        "current_assets / current_liabilities",
        True,
    ),
    FinancialMetric.DEBT_TO_EQUITY_RATIO: MetricDefinition(
        FinancialMetric.DEBT_TO_EQUITY_RATIO,
        FinancialUnit.RATIO,
        (FinancialMetric.TOTAL_DEBT, FinancialMetric.TOTAL_EQUITY),
        "total_debt / total_equity",
        True,
    ),
    FinancialMetric.RETURN_ON_EQUITY: MetricDefinition(
        FinancialMetric.RETURN_ON_EQUITY,
        FinancialUnit.PERCENT,
        (FinancialMetric.NET_PROFIT, FinancialMetric.TOTAL_EQUITY),
        "net_profit / total_equity * 100",
        True,
    ),
    FinancialMetric.RETURN_ON_ASSETS: MetricDefinition(
        FinancialMetric.RETURN_ON_ASSETS,
        FinancialUnit.PERCENT,
        (FinancialMetric.NET_PROFIT, FinancialMetric.TOTAL_ASSETS),
        "net_profit / total_assets * 100",
        True,
    ),
    FinancialMetric.CURRENT_ASSETS: MetricDefinition(
        FinancialMetric.CURRENT_ASSETS, FinancialUnit.CURRENCY
    ),
    FinancialMetric.CURRENT_LIABILITIES: MetricDefinition(
        FinancialMetric.CURRENT_LIABILITIES, FinancialUnit.CURRENCY
    ),
    FinancialMetric.TOTAL_DEBT: MetricDefinition(
        FinancialMetric.TOTAL_DEBT, FinancialUnit.CURRENCY
    ),
    FinancialMetric.TOTAL_EQUITY: MetricDefinition(
        FinancialMetric.TOTAL_EQUITY, FinancialUnit.CURRENCY
    ),
    FinancialMetric.TOTAL_ASSETS: MetricDefinition(
        FinancialMetric.TOTAL_ASSETS, FinancialUnit.CURRENCY
    ),
}

SUPPORTED_METRICS = tuple(
    metric
    for metric in FinancialMetric
    if metric
    not in {
        FinancialMetric.CURRENT_ASSETS,
        FinancialMetric.CURRENT_LIABILITIES,
        FinancialMetric.TOTAL_DEBT,
        FinancialMetric.TOTAL_EQUITY,
        FinancialMetric.TOTAL_ASSETS,
    }
)


def get_metric_definition(metric: FinancialMetric) -> MetricDefinition:
    try:
        return METRIC_DEFINITIONS[metric]
    except KeyError as error:
        raise ValueError(f"Unsupported financial metric: {metric.value}.") from error
