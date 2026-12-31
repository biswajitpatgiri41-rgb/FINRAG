from datetime import date
from decimal import Decimal, localcontext
from uuid import UUID

import pytest
from finrag_core.financial import (
    analyze_trend,
    calculate_current_ratio,
    calculate_debt_to_equity,
    calculate_ebitda_margin,
    calculate_net_profit_margin,
    calculate_operating_margin,
    calculate_return_on_assets,
    calculate_return_on_equity,
    calculate_revenue_growth,
    compare_companies,
    compare_financial_periods,
    identify_company,
    identify_fiscal_year,
    normalize_currency,
    normalize_metric_name,
    normalize_observation,
)
from finrag_core.schemas.financial import (
    AccountingBasis,
    CalculationStatus,
    CompanyIdentifier,
    CompanyIdentity,
    CompanyMatchStatus,
    FinancialMetric,
    FinancialObservationInput,
    FinancialProvenance,
    FiscalPeriod,
    PeriodType,
)
from pydantic import ValidationError

COMPANY_ID = UUID("00000000-0000-0000-0000-000000000001")
WORKSPACE_ID = UUID("00000000-0000-0000-0000-000000000010")


def company(
    name: str = "Acme Corporation",
    *,
    company_id: UUID = COMPANY_ID,
    ticker: str = "ACME",
    exchange: str = "NYSE",
) -> CompanyIdentity:
    return CompanyIdentity(
        id=company_id,
        workspace_id=WORKSPACE_ID,
        name=name,
        ticker=ticker,
        exchange=exchange,
        aliases=["Acme Corp"],
    )


def period(
    fiscal_year: int,
    *,
    period_type: PeriodType = PeriodType.FISCAL_YEAR,
    quarter: int | None = None,
    instant: bool = False,
    end_month: int = 3,
    end_day: int = 31,
) -> FiscalPeriod:
    end = date(fiscal_year, end_month, end_day)
    if instant:
        start = end
        period_type = PeriodType.INSTANT
        quarter = None
    elif period_type == PeriodType.FISCAL_QUARTER:
        start = date(fiscal_year, 1, 1)
        end = date(fiscal_year, 3, 31)
    else:
        start = date(fiscal_year - 1, 4, 1)
    return FiscalPeriod(
        period_type=period_type,
        fiscal_year=fiscal_year,
        fiscal_quarter=quarter,
        start_date=start,
        end_date=end,
    )


def observation(
    metric: FinancialMetric | str,
    value: str | None,
    *,
    fiscal_year: int = 2025,
    unit: str = "crore",
    currency: str | None = "INR",
    basis: AccountingBasis = AccountingBasis.CONSOLIDATED,
    company_identity: CompanyIdentity | None = None,
    fiscal_period: FiscalPeriod | None = None,
    missing_reason: str | None = None,
):
    metric_key = normalize_metric_name(metric)
    if metric_key in {
        FinancialMetric.CURRENT_RATIO,
        FinancialMetric.DEBT_TO_EQUITY_RATIO,
    }:
        unit = "ratio"
        currency = None
    elif metric_key in {
        FinancialMetric.REVENUE_GROWTH,
        FinancialMetric.OPERATING_MARGIN,
        FinancialMetric.NET_PROFIT_MARGIN,
        FinancialMetric.EBITDA_MARGIN,
        FinancialMetric.RETURN_ON_EQUITY,
        FinancialMetric.RETURN_ON_ASSETS,
    }:
        unit = "percent"
        currency = None
    elif metric_key == FinancialMetric.EARNINGS_PER_SHARE:
        unit = "currency per share"
    raw = FinancialObservationInput(
        company=company_identity or company(),
        period=fiscal_period or period(fiscal_year),
        metric=metric_key,
        value=Decimal(value) if value is not None else None,
        unit=unit,
        currency=currency,
        accounting_basis=basis,
        source=FinancialProvenance(
            source_reference=f"annual filing FY{fiscal_year}, {metric_key.value}"
        ),
        missing_reason=missing_reason,
    )
    return normalize_observation(raw)


@pytest.mark.parametrize(
    ("reported_unit", "reported_value", "expected"),
    [
        ("lakh", "2.5", "250000"),
        ("crore", "2", "20000000"),
        ("million", "3", "3000000"),
        ("billion", "0.5", "500000000"),
        ("thousand", "4", "4000"),
    ],
)
def test_amounts_normalize_to_base_currency_units(
    reported_unit: str, reported_value: str, expected: str
) -> None:
    normalized = observation(
        FinancialMetric.REVENUE,
        reported_value,
        unit=reported_unit,
    )
    assert normalized.value == Decimal(expected)
    assert normalized.reported_value == Decimal(reported_value)
    assert normalized.reported_unit == reported_unit
    assert normalized.currency == "INR"


def test_currency_and_metric_aliases_are_normalized() -> None:
    assert normalize_currency("Rs.") == "INR"
    assert normalize_currency(" usd ") == "USD"
    assert normalize_metric_name("  Sales  ") == FinancialMetric.REVENUE
    assert normalize_metric_name("Net income") == FinancialMetric.NET_PROFIT
    with pytest.raises(ValueError, match="ambiguous"):
        normalize_currency("$")
    with pytest.raises(ValueError, match="ambiguous"):
        normalize_currency("¥")


def test_company_identification_reports_ambiguous_ticker_and_resolves_exchange() -> None:
    candidates = [
        company(company_id=UUID(int=1), exchange="NYSE"),
        company(company_id=UUID(int=2), exchange="NASDAQ", name="Acme Holdings"),
    ]
    ambiguous = identify_company(
        CompanyIdentifier(workspace_id=WORKSPACE_ID, ticker="acme"), candidates
    )
    assert ambiguous.status == CompanyMatchStatus.AMBIGUOUS
    resolved = identify_company(
        CompanyIdentifier(workspace_id=WORKSPACE_ID, ticker="ACME", exchange="nasdaq"),
        candidates,
    )
    assert resolved.status == CompanyMatchStatus.MATCHED
    assert resolved.company == candidates[1]
    alias_match = identify_company(
        CompanyIdentifier(workspace_id=WORKSPACE_ID, name="ACME, CORP."),
        [candidates[0]],
    )
    assert alias_match.status == CompanyMatchStatus.MATCHED
    foreign_company = candidates[0].model_copy(
        update={"workspace_id": UUID("00000000-0000-0000-0000-000000000020")}
    )
    isolated = identify_company(
        CompanyIdentifier(workspace_id=WORKSPACE_ID, ticker="ACME"),
        [foreign_company],
    )
    assert isolated.status == CompanyMatchStatus.NOT_FOUND


def test_fiscal_year_requires_company_specific_year_end() -> None:
    assert (
        identify_fiscal_year(
            date(2024, 4, 1),
            date(2025, 3, 31),
            fiscal_year_end_month=3,
            fiscal_year_end_day=31,
        )
        == 2025
    )
    with pytest.raises(ValueError, match="configured fiscal year end"):
        identify_fiscal_year(
            date(2024, 1, 1),
            date(2024, 12, 31),
            fiscal_year_end_month=3,
            fiscal_year_end_day=31,
        )


def test_missing_value_requires_a_reason() -> None:
    with pytest.raises(ValidationError, match="missing_reason"):
        FinancialObservationInput(
            company=company(),
            period=period(2025),
            metric=FinancialMetric.REVENUE,
            value=None,
            unit="crore",
            currency="INR",
            source=FinancialProvenance(source_reference="Annual report p. 5"),
        )


def test_flow_and_balance_sheet_metrics_require_correct_period_kinds() -> None:
    with pytest.raises(ValidationError, match="instant period"):
        observation(
            FinancialMetric.CURRENT_ASSETS,
            "5",
            fiscal_period=period(2025),
        )
    with pytest.raises(ValidationError, match="fiscal period"):
        observation(
            FinancialMetric.REVENUE,
            "5",
            fiscal_period=period(2025, instant=True),
        )


def test_revenue_growth_matches_independently_calculated_expected_value() -> None:
    previous = observation(FinancialMetric.REVENUE, "500", fiscal_year=2024)
    current = observation(FinancialMetric.REVENUE, "650", fiscal_year=2025)
    result = calculate_revenue_growth(current, previous)
    assert result.status == CalculationStatus.CALCULATED
    assert result.value == Decimal(30)
    assert result.audit.formula == "(current_revenue - prior_revenue) / prior_revenue * 100"
    assert [item.value for item in result.audit.inputs] == [
        Decimal(5000000000),
        Decimal(6500000000),
    ]
    assert [item.period.fiscal_year for item in result.audit.inputs] == [2024, 2025]
    assert [item.reported_unit for item in result.audit.inputs] == ["crore", "crore"]
    assert all(
        item.accounting_basis == AccountingBasis.CONSOLIDATED for item in result.audit.inputs
    )
    assert all(item.source.source_reference for item in result.audit.inputs)


def test_decimal_results_do_not_depend_on_process_precision() -> None:
    with localcontext() as context:
        context.prec = 3
        previous = observation(FinancialMetric.REVENUE, "500", fiscal_year=2024)
        current = observation(FinancialMetric.REVENUE, "650", fiscal_year=2025)
        result = calculate_revenue_growth(current, previous)
    assert result.value == Decimal(30)
    assert result.audit.method == "decimal_arithmetic_precision_50"


def test_revenue_growth_refuses_currency_basis_and_nonconsecutive_year_mixing() -> None:
    previous = observation(FinancialMetric.REVENUE, "500", fiscal_year=2024)
    with pytest.raises(ValueError, match="Different currencies"):
        calculate_revenue_growth(
            observation(FinancialMetric.REVENUE, "650", fiscal_year=2025, currency="USD"),
            previous,
        )
    standalone = observation(
        FinancialMetric.REVENUE,
        "650",
        fiscal_year=2025,
        basis=AccountingBasis.STANDALONE,
    )
    with pytest.raises(ValueError, match="cannot be combined"):
        calculate_revenue_growth(standalone, previous)
    with pytest.raises(ValueError, match="consecutive"):
        calculate_revenue_growth(
            observation(FinancialMetric.REVENUE, "650", fiscal_year=2026),
            previous,
        )
    unspecified = observation(
        FinancialMetric.REVENUE,
        "500",
        fiscal_year=2024,
        basis=AccountingBasis.UNSPECIFIED,
    )
    with pytest.raises(ValueError, match="explicitly identified"):
        calculate_revenue_growth(
            observation(FinancialMetric.REVENUE, "650", fiscal_year=2025),
            unspecified,
        )


def test_margin_functions_normalize_mixed_scales_before_calculation() -> None:
    revenue = observation(FinancialMetric.REVENUE, "2", unit="crore")
    operating_income = observation(FinancialMetric.OPERATING_INCOME, "50", unit="lakh")
    net_profit = observation(FinancialMetric.NET_PROFIT, "0.4", unit="crore")
    ebitda = observation(FinancialMetric.EBITDA, "1", unit="crore")
    assert calculate_operating_margin(operating_income, revenue).value == Decimal(25)
    assert calculate_net_profit_margin(net_profit, revenue).value == Decimal(20)
    assert calculate_ebitda_margin(ebitda, revenue).value == Decimal(50)


def test_ratio_functions_use_deterministic_normalized_amounts() -> None:
    assets = observation(
        FinancialMetric.CURRENT_ASSETS,
        "5",
        fiscal_period=period(2025, instant=True),
    )
    liabilities = observation(
        FinancialMetric.CURRENT_LIABILITIES,
        "250",
        unit="lakh",
        fiscal_period=period(2025, instant=True),
    )
    debt = observation(
        FinancialMetric.TOTAL_DEBT,
        "2",
        fiscal_period=period(2025, instant=True),
    )
    equity = observation(
        FinancialMetric.TOTAL_EQUITY,
        "4",
        fiscal_period=period(2025, instant=True),
    )
    assert calculate_current_ratio(assets, liabilities).value == Decimal(2)
    assert calculate_debt_to_equity(debt, equity).value == Decimal("0.5")


def test_return_metrics_pair_fiscal_profit_with_same_year_end_balance() -> None:
    net_profit = observation(FinancialMetric.NET_PROFIT, "20")
    equity = observation(
        FinancialMetric.TOTAL_EQUITY,
        "100",
        fiscal_period=period(2025, instant=True),
    )
    assets = observation(
        FinancialMetric.TOTAL_ASSETS,
        "200",
        fiscal_period=period(2025, instant=True),
    )
    assert calculate_return_on_equity(net_profit, equity).value == Decimal(20)
    assert calculate_return_on_assets(net_profit, assets).value == Decimal(10)
    wrong_date = observation(
        FinancialMetric.TOTAL_EQUITY,
        "100",
        fiscal_period=period(2024, instant=True),
    )
    with pytest.raises(ValueError, match="same period end"):
        calculate_return_on_equity(net_profit, wrong_date)


def test_missing_and_zero_denominators_are_not_reported_as_zero_results() -> None:
    missing_profit = observation(
        FinancialMetric.NET_PROFIT,
        None,
        missing_reason="Not disclosed",
    )
    revenue = observation(FinancialMetric.REVENUE, "100")
    missing = calculate_net_profit_margin(missing_profit, revenue)
    assert missing.status == CalculationStatus.MISSING_DATA
    assert missing.value is None
    assert "no zero was substituted" in (missing.reason or "")

    zero_revenue = observation(FinancialMetric.REVENUE, "0")
    profit = observation(FinancialMetric.NET_PROFIT, "10")
    undefined = calculate_net_profit_margin(profit, zero_revenue)
    assert undefined.status == CalculationStatus.UNDEFINED
    assert undefined.value is None

    zero_liabilities = observation(
        FinancialMetric.CURRENT_LIABILITIES,
        "0",
        fiscal_period=period(2025, instant=True),
    )
    current_assets = observation(
        FinancialMetric.CURRENT_ASSETS,
        "5",
        fiscal_period=period(2025, instant=True),
    )
    assert calculate_current_ratio(current_assets, zero_liabilities).status == (
        CalculationStatus.UNDEFINED
    )


def test_margin_rejects_different_companies_or_periods() -> None:
    revenue = observation(FinancialMetric.REVENUE, "100")
    other_company = observation(
        FinancialMetric.OPERATING_INCOME,
        "20",
        company_identity=company(company_id=UUID("00000000-0000-0000-0000-000000000002")),
    )
    with pytest.raises(ValueError, match="different companies"):
        calculate_operating_margin(other_company, revenue)
    other_period = observation(
        FinancialMetric.OPERATING_INCOME,
        "20",
        fiscal_year=2024,
    )
    with pytest.raises(ValueError, match="same fiscal period"):
        calculate_operating_margin(other_period, revenue)
    foreign_workspace_company = company(
        "Foreign Tenant Co",
        company_id=UUID("00000000-0000-0000-0000-000000000003"),
    ).model_copy(update={"workspace_id": UUID("00000000-0000-0000-0000-000000000020")})
    foreign_observation = observation(
        FinancialMetric.OPERATING_INCOME,
        "20",
        company_identity=foreign_workspace_company,
    )
    with pytest.raises(ValueError, match="different workspaces"):
        calculate_operating_margin(foreign_observation, revenue)


def test_trend_is_ordered_and_does_not_bridge_missing_fiscal_years() -> None:
    series = [
        observation(FinancialMetric.REVENUE, "726", fiscal_year=2026),
        observation(FinancialMetric.REVENUE, "500", fiscal_year=2024),
        observation(FinancialMetric.REVENUE, "600", fiscal_year=2025),
    ]
    trend = analyze_trend(series)
    assert [item.period.fiscal_year for item in trend.observations] == [2024, 2025, 2026]
    assert [item.percent_change for item in trend.year_over_year_changes] == [
        Decimal(20),
        Decimal(21),
    ]
    with_gap = analyze_trend([series[1], series[0]])
    assert with_gap.year_over_year_changes[0].status == CalculationStatus.MISSING_DATA
    assert with_gap.year_over_year_changes[0].percent_change is None


def test_company_comparison_requires_matching_currency_basis_and_actual_periods() -> None:
    left = observation(FinancialMetric.REVENUE, "500", company_identity=company())
    right_company = company(
        "Beta Corporation",
        company_id=UUID("00000000-0000-0000-0000-000000000002"),
        ticker="BETA",
    )
    right = observation(FinancialMetric.REVENUE, "650", company_identity=right_company)
    result = compare_companies(left, right)
    assert result.difference == Decimal(1500000000)
    assert result.status == CalculationStatus.CALCULATED
    assert len(result.audit.inputs) == 2

    with pytest.raises(ValueError, match="Different currencies"):
        compare_companies(
            left,
            observation(
                FinancialMetric.REVENUE,
                "650",
                currency="USD",
                company_identity=right_company,
            ),
        )
    with pytest.raises(ValueError, match="actual dates"):
        compare_companies(
            left,
            observation(
                FinancialMetric.REVENUE,
                "650",
                company_identity=right_company,
                fiscal_period=period(2025, end_month=12, end_day=31),
            ),
        )
    foreign_workspace_company = right_company.model_copy(
        update={"workspace_id": UUID("00000000-0000-0000-0000-000000000020")}
    )
    with pytest.raises(ValueError, match="cross workspace"):
        compare_companies(
            left,
            observation(
                FinancialMetric.REVENUE,
                "650",
                company_identity=foreign_workspace_company,
            ),
        )


def test_company_comparison_does_not_mix_consolidated_and_standalone_values() -> None:
    with pytest.raises(ValueError, match="cannot be compared"):
        compare_companies(
            observation(FinancialMetric.REVENUE, "500"),
            observation(
                FinancialMetric.REVENUE,
                "650",
                basis=AccountingBasis.STANDALONE,
                company_identity=company(
                    "Beta Corporation",
                    company_id=UUID("00000000-0000-0000-0000-000000000002"),
                    ticker="BETA",
                ),
            ),
        )


def test_financial_period_comparison_returns_audited_absolute_and_percent_changes() -> None:
    previous = observation(FinancialMetric.REVENUE, "500", fiscal_year=2024)
    current = observation(FinancialMetric.REVENUE, "650", fiscal_year=2025)

    result = compare_financial_periods(previous, current)

    assert result.status == CalculationStatus.CALCULATED
    assert result.difference == Decimal(1500000000)
    assert result.percent_change == Decimal(30)
    assert result.audit.formula.startswith("current_value - previous_value")
    assert [item.period.fiscal_year for item in result.audit.inputs] == [2024, 2025]


def test_financial_period_comparison_handles_zero_and_missing_values() -> None:
    zero = observation(FinancialMetric.REVENUE, "0", fiscal_year=2024)
    current = observation(FinancialMetric.REVENUE, "650", fiscal_year=2025)
    undefined = compare_financial_periods(zero, current)
    assert undefined.status == CalculationStatus.UNDEFINED
    assert undefined.difference == Decimal(6500000000)
    assert undefined.percent_change is None

    missing = observation(
        FinancialMetric.REVENUE,
        None,
        fiscal_year=2024,
        missing_reason="Not disclosed",
    )
    incomplete = compare_financial_periods(missing, current)
    assert incomplete.status == CalculationStatus.MISSING_DATA
    assert incomplete.difference is None
    assert incomplete.percent_change is None
