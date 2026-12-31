"""Deterministic financial normalization, calculations, and comparisons."""

from finrag_core.financial.calculations import (
    calculate_margin,
    calculate_ratio,
    calculate_revenue_growth,
)
from finrag_core.financial.comparisons import (
    analyze_trend,
    compare_companies,
    compare_financial_periods,
    year_over_year_change,
)
from finrag_core.financial.metrics import (
    METRIC_DEFINITIONS,
    SUPPORTED_METRICS,
    get_metric_definition,
)
from finrag_core.financial.normalization import (
    identify_company,
    identify_fiscal_year,
    normalize_company_identity,
    normalize_company_name,
    normalize_currency,
    normalize_observation,
    normalize_ticker,
    normalize_unit,
)
from finrag_core.financial.ratios import (
    calculate_current_ratio,
    calculate_debt_to_equity,
    calculate_ebitda_margin,
    calculate_net_profit_margin,
    calculate_operating_margin,
    calculate_return_on_assets,
    calculate_return_on_equity,
)
from finrag_core.schemas.financial import normalize_metric_name

__all__ = [
    "METRIC_DEFINITIONS",
    "SUPPORTED_METRICS",
    "analyze_trend",
    "calculate_current_ratio",
    "calculate_debt_to_equity",
    "calculate_ebitda_margin",
    "calculate_margin",
    "calculate_net_profit_margin",
    "calculate_operating_margin",
    "calculate_ratio",
    "calculate_return_on_assets",
    "calculate_return_on_equity",
    "calculate_revenue_growth",
    "compare_companies",
    "compare_financial_periods",
    "get_metric_definition",
    "identify_company",
    "identify_fiscal_year",
    "normalize_company_identity",
    "normalize_company_name",
    "normalize_currency",
    "normalize_metric_name",
    "normalize_observation",
    "normalize_ticker",
    "normalize_unit",
    "year_over_year_change",
]
