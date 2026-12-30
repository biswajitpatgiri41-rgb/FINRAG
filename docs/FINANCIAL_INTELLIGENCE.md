# Financial Intelligence Core

Financial normalization and arithmetic live in `finrag_core`; adapters must call
these services rather than asking a model to calculate values. Inputs and results
use typed Pydantic schemas in `finrag_core.schemas.financial`.

## Normalize observations

Every observation carries a company identity, an explicitly labeled fiscal
period with its actual start/end dates, accounting basis, reported unit and
currency, workspace identity, and source provenance. Workspace identity must
come from authenticated backend context, not a client-supplied company selector.
Fiscal years are never inferred from calendar
years. `identify_fiscal_year` only derives an end-year label when the company's
fiscal year-end month and day are supplied.

`normalize_observation` converts lakh, crore, thousand, million, and billion
amounts into base currency units while retaining the reported value and unit.
It normalizes a currency code or recognized alias, but it does not perform FX
conversion. Ambiguous currency symbols such as `$` and `¥` must be replaced with
an explicit three-letter code. The core checks code format and known aliases;
it does not validate codes against an external ISO-4217 registry. Amount observations require a currency; ratio and
percentage observations do not accept one.

Company matching uses exact normalized names, aliases, and tickers. If a ticker
maps to multiple exchanges or a name is ambiguous, the result reports ambiguity
instead of choosing a company.

## Calculate and compare

```python
from datetime import date
from decimal import Decimal
from uuid import UUID

from finrag_core.financial import calculate_revenue_growth, normalize_observation
from finrag_core.schemas.financial import (
    AccountingBasis,
    CompanyIdentity,
    FinancialMetric,
    FinancialObservationInput,
    FinancialProvenance,
    FiscalPeriod,
    PeriodType,
)

def revenue(fiscal_year: int, amount: str, authenticated_workspace_id: UUID):
    company = CompanyIdentity(
        workspace_id=authenticated_workspace_id,
        name="Example Co",
        ticker="EXM",
    )
    return normalize_observation(
        FinancialObservationInput(
            company=company,
            period=FiscalPeriod(
                period_type=PeriodType.FISCAL_YEAR,
                fiscal_year=fiscal_year,
                start_date=date(fiscal_year - 1, 4, 1),
                end_date=date(fiscal_year, 3, 31),
            ),
            metric=FinancialMetric.REVENUE,
            value=Decimal(amount),
            unit="crore",
            currency="INR",
            accounting_basis=AccountingBasis.CONSOLIDATED,
            source=FinancialProvenance(
                source_reference=f"Example Co annual report FY{fiscal_year}"
            ),
        )
    )

trusted_workspace_id = UUID("00000000-0000-0000-0000-000000000010")
result = calculate_revenue_growth(
    revenue(2025, "650", trusted_workspace_id),
    revenue(2024, "500", trusted_workspace_id),
)
assert result.value == Decimal("30")
```

Margins use operating income, net profit, or EBITDA divided by revenue, times
100. Current ratio and debt-to-equity use their named balance-sheet operands.
ROE and ROA use the supplied net profit divided by the supplied fiscal-year-end
equity/assets, times 100; the audit formula and source observations make that
denominator choice explicit. These functions do not infer average balances.

`calculate_revenue_growth`, margin and ratio functions return typed results with
status, formula, input snapshots, and source references. Missing inputs produce
`missing_data`; a zero denominator produces `undefined`. Neither case returns a
success-shaped zero. Decimal operations use a fixed 50-digit precision independent
of the process-wide decimal context. Calculations reject unspecified or mixed accounting bases,
different currencies, incompatible periods, and incompatible normalized units.

Year-over-year trend analysis sorts by the explicit fiscal-year labels and
reports gaps instead of interpolating or bridging missing years. Company
comparisons require the same metric, fiscal label, accounting basis, currency,
and actual period dates. No exchange-rate conversion is performed.

The financial calculation schemas and functions are core building blocks. This
phase does not add API/MCP routes, ingestion/extraction of observations, a
currency-rate source, or persistence adapters for calculation audit results.
