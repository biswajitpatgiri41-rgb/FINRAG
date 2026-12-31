"""Typed financial observations, periods, provenance, and calculation results."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class FinancialMetric(str, Enum):
    REVENUE = "revenue"
    REVENUE_GROWTH = "revenue_growth"
    OPERATING_INCOME = "operating_income"
    OPERATING_MARGIN = "operating_margin"
    NET_PROFIT = "net_profit"
    NET_PROFIT_MARGIN = "net_profit_margin"
    EBITDA = "ebitda"
    EBITDA_MARGIN = "ebitda_margin"
    EARNINGS_PER_SHARE = "earnings_per_share"
    CURRENT_RATIO = "current_ratio"
    DEBT_TO_EQUITY_RATIO = "debt_to_equity_ratio"
    RETURN_ON_EQUITY = "return_on_equity"
    RETURN_ON_ASSETS = "return_on_assets"
    CURRENT_ASSETS = "current_assets"
    CURRENT_LIABILITIES = "current_liabilities"
    TOTAL_DEBT = "total_debt"
    TOTAL_EQUITY = "total_equity"
    TOTAL_ASSETS = "total_assets"


class FinancialUnit(str, Enum):
    CURRENCY = "currency"
    CURRENCY_PER_SHARE = "currency_per_share"
    PERCENT = "percent"
    RATIO = "ratio"


class AccountingBasis(str, Enum):
    CONSOLIDATED = "consolidated"
    STANDALONE = "standalone"
    UNSPECIFIED = "unspecified"


class PeriodType(str, Enum):
    FISCAL_YEAR = "fiscal_year"
    FISCAL_QUARTER = "fiscal_quarter"
    YEAR_TO_DATE = "year_to_date"
    INSTANT = "instant"


class CalculationStatus(str, Enum):
    CALCULATED = "calculated"
    MISSING_DATA = "missing_data"
    UNDEFINED = "undefined"


class CompanyMatchStatus(str, Enum):
    MATCHED = "matched"
    NOT_FOUND = "not_found"
    AMBIGUOUS = "ambiguous"


class FinancialSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CompanyIdentity(FinancialSchema):
    id: UUID = Field(default_factory=uuid4)
    workspace_id: UUID
    name: str = Field(min_length=1, max_length=300)
    ticker: str | None = Field(default=None, max_length=32)
    exchange: str | None = Field(default=None, max_length=100)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    aliases: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Company name cannot be blank.")
        return cleaned

    @field_validator("ticker", "exchange", "country_code")
    @classmethod
    def normalize_identifiers(cls, value: str | None, info: object) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        field_name = getattr(info, "field_name", "")
        return cleaned.upper() if field_name in {"ticker", "country_code"} else cleaned

    @field_validator("aliases")
    @classmethod
    def clean_aliases(cls, values: list[str]) -> list[str]:
        aliases = [" ".join(value.split()) for value in values]
        if any(not alias for alias in aliases):
            raise ValueError("Company aliases cannot be blank.")
        return list(dict.fromkeys(aliases))


class CompanyIdentifier(FinancialSchema):
    workspace_id: UUID
    name: str | None = Field(default=None, max_length=300)
    ticker: str | None = Field(default=None, max_length=32)
    exchange: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def require_selector(self) -> CompanyIdentifier:
        if not any((self.name, self.ticker)):
            raise ValueError("Provide a company name or ticker.")
        return self


class FiscalPeriod(FinancialSchema):
    period_type: PeriodType
    fiscal_year: int = Field(ge=1, le=9999)
    start_date: date
    end_date: date
    fiscal_quarter: int | None = Field(default=None, ge=1, le=4)

    @model_validator(mode="after")
    def validate_period(self) -> FiscalPeriod:
        if self.start_date > self.end_date:
            raise ValueError("Financial period start_date must not follow end_date.")
        if self.period_type == PeriodType.FISCAL_QUARTER and self.fiscal_quarter is None:
            raise ValueError("Fiscal-quarter periods require fiscal_quarter.")
        if self.period_type != PeriodType.FISCAL_QUARTER and self.fiscal_quarter is not None:
            raise ValueError("fiscal_quarter is only valid for fiscal-quarter periods.")
        if self.period_type == PeriodType.INSTANT and self.start_date != self.end_date:
            raise ValueError("Instant periods must have identical start and end dates.")
        return self


class FinancialProvenance(FinancialSchema):
    source_reference: str | None = Field(default=None, max_length=1000)
    document_id: UUID | None = None
    document_version_id: UUID | None = None
    page_numbers: list[int] = Field(default_factory=list, max_length=1000)
    table_id: UUID | None = None
    chunk_ids: list[UUID] = Field(default_factory=list, max_length=1000)

    @field_validator("source_reference")
    @classmethod
    def clean_source_reference(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("page_numbers")
    @classmethod
    def validate_page_numbers(cls, values: list[int]) -> list[int]:
        if any(page < 1 for page in values):
            raise ValueError("Source page numbers must be positive and one-based.")
        return sorted(set(values))

    @model_validator(mode="after")
    def require_provenance(self) -> FinancialProvenance:
        if not any(
            (
                self.source_reference,
                self.document_id,
                self.document_version_id,
                self.chunk_ids,
            )
        ):
            raise ValueError("Financial observations require a source reference.")
        if (self.page_numbers or self.table_id) and self.document_id is None:
            raise ValueError("Page and table provenance requires document_id.")
        return self


_METRIC_ALIASES = {
    "sales": FinancialMetric.REVENUE,
    "turnover": FinancialMetric.REVENUE,
    "revenue growth": FinancialMetric.REVENUE_GROWTH,
    "operating profit": FinancialMetric.OPERATING_INCOME,
    "operating margin": FinancialMetric.OPERATING_MARGIN,
    "net income": FinancialMetric.NET_PROFIT,
    "net earnings": FinancialMetric.NET_PROFIT,
    "net profit margin": FinancialMetric.NET_PROFIT_MARGIN,
    "ebitda margin": FinancialMetric.EBITDA_MARGIN,
    "eps": FinancialMetric.EARNINGS_PER_SHARE,
    "earnings per share": FinancialMetric.EARNINGS_PER_SHARE,
    "current ratio": FinancialMetric.CURRENT_RATIO,
    "debt to equity": FinancialMetric.DEBT_TO_EQUITY_RATIO,
    "debt equity ratio": FinancialMetric.DEBT_TO_EQUITY_RATIO,
    "return on equity": FinancialMetric.RETURN_ON_EQUITY,
    "roe": FinancialMetric.RETURN_ON_EQUITY,
    "return on assets": FinancialMetric.RETURN_ON_ASSETS,
    "roa": FinancialMetric.RETURN_ON_ASSETS,
    "current assets": FinancialMetric.CURRENT_ASSETS,
    "current liabilities": FinancialMetric.CURRENT_LIABILITIES,
    "total debt": FinancialMetric.TOTAL_DEBT,
    "total equity": FinancialMetric.TOTAL_EQUITY,
    "total assets": FinancialMetric.TOTAL_ASSETS,
}

_INSTANT_METRICS = {
    FinancialMetric.CURRENT_RATIO,
    FinancialMetric.DEBT_TO_EQUITY_RATIO,
    FinancialMetric.CURRENT_ASSETS,
    FinancialMetric.CURRENT_LIABILITIES,
    FinancialMetric.TOTAL_DEBT,
    FinancialMetric.TOTAL_EQUITY,
    FinancialMetric.TOTAL_ASSETS,
}
_CURRENCY_METRICS = {
    FinancialMetric.REVENUE,
    FinancialMetric.OPERATING_INCOME,
    FinancialMetric.NET_PROFIT,
    FinancialMetric.EBITDA,
    FinancialMetric.CURRENT_ASSETS,
    FinancialMetric.CURRENT_LIABILITIES,
    FinancialMetric.TOTAL_DEBT,
    FinancialMetric.TOTAL_EQUITY,
    FinancialMetric.TOTAL_ASSETS,
}
_PERCENT_METRICS = {
    FinancialMetric.REVENUE_GROWTH,
    FinancialMetric.OPERATING_MARGIN,
    FinancialMetric.NET_PROFIT_MARGIN,
    FinancialMetric.EBITDA_MARGIN,
    FinancialMetric.RETURN_ON_EQUITY,
    FinancialMetric.RETURN_ON_ASSETS,
}
_RATIO_METRICS = {
    FinancialMetric.CURRENT_RATIO,
    FinancialMetric.DEBT_TO_EQUITY_RATIO,
}


def financial_metric_unit(metric: FinancialMetric) -> FinancialUnit:
    if metric in _CURRENCY_METRICS:
        return FinancialUnit.CURRENCY
    if metric == FinancialMetric.EARNINGS_PER_SHARE:
        return FinancialUnit.CURRENCY_PER_SHARE
    if metric in _PERCENT_METRICS:
        return FinancialUnit.PERCENT
    if metric in _RATIO_METRICS:
        return FinancialUnit.RATIO
    raise ValueError(f"No normalized unit is defined for {metric.value}.")


def normalize_metric_name(value: str | FinancialMetric) -> FinancialMetric:
    if isinstance(value, FinancialMetric):
        return value
    normalized = unicodedata.normalize("NFKC", value).casefold().replace("_", " ")
    normalized = " ".join(re.sub(r"[^\w]+", " ", normalized).split())
    if normalized in _METRIC_ALIASES:
        return _METRIC_ALIASES[normalized]
    try:
        return FinancialMetric(normalized.replace(" ", "_"))
    except ValueError as error:
        raise ValueError(f"Unsupported financial metric: {value!r}.") from error


class FinancialObservationInput(FinancialSchema):
    id: UUID = Field(default_factory=uuid4)
    company: CompanyIdentity
    period: FiscalPeriod
    metric: FinancialMetric
    value: Decimal | None = Field(max_digits=30, decimal_places=10)
    unit: str = Field(min_length=1, max_length=80)
    currency: str | None = Field(default=None, max_length=20)
    accounting_basis: AccountingBasis = AccountingBasis.UNSPECIFIED
    source: FinancialProvenance
    missing_reason: str | None = Field(default=None, max_length=500)

    @field_validator("metric", mode="before")
    @classmethod
    def parse_metric(cls, value: str | FinancialMetric) -> FinancialMetric:
        return normalize_metric_name(value)

    @field_validator("value")
    @classmethod
    def require_finite_value(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("Financial observations must be finite decimals.")
        return value

    @field_validator("unit")
    @classmethod
    def clean_unit(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Financial observation unit cannot be blank.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def clean_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("missing_reason")
    @classmethod
    def clean_missing_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def validate_missing_value(self) -> FinancialObservationInput:
        if self.value is None and self.missing_reason is None:
            raise ValueError("Missing financial values require an explicit missing_reason.")
        if self.value is not None and self.missing_reason is not None:
            raise ValueError("missing_reason is only valid when value is missing.")
        if self.metric in _INSTANT_METRICS and self.period.period_type != PeriodType.INSTANT:
            raise ValueError(f"{self.metric.value} observations require an instant period.")
        if self.metric not in _INSTANT_METRICS and self.period.period_type == PeriodType.INSTANT:
            raise ValueError(f"{self.metric.value} observations require a fiscal period.")
        return self


class NormalizedFinancialObservation(FinancialSchema):
    id: UUID
    company: CompanyIdentity
    period: FiscalPeriod
    metric: FinancialMetric
    reported_value: Decimal | None
    reported_unit: str = Field(min_length=1, max_length=80)
    value: Decimal | None
    unit: FinancialUnit
    unit_scale: Decimal
    currency: str | None
    accounting_basis: AccountingBasis
    source: FinancialProvenance
    missing_reason: str | None = None

    @field_validator("reported_value", "value")
    @classmethod
    def require_finite_normalized_values(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("Normalized financial values must be finite decimals.")
        return value

    @model_validator(mode="after")
    def validate_normalized_value(self) -> NormalizedFinancialObservation:
        expected_unit = financial_metric_unit(self.metric)
        if self.unit != expected_unit:
            raise ValueError(f"{self.metric.value} must use the {expected_unit.value} unit.")
        currency_required = expected_unit in {
            FinancialUnit.CURRENCY,
            FinancialUnit.CURRENCY_PER_SHARE,
        }
        if currency_required != (self.currency is not None):
            raise ValueError("Financial observation currency does not match its normalized unit.")
        if self.currency is not None and re.fullmatch(r"[A-Z]{3}", self.currency) is None:
            raise ValueError("Normalized currency must use a three-letter uppercase code.")
        if not self.unit_scale.is_finite() or self.unit_scale <= 0:
            raise ValueError("Financial observation unit_scale must be a positive finite decimal.")
        if self.reported_value is None:
            if self.value is not None or self.missing_reason is None:
                raise ValueError(
                    "Missing normalized values require a reason and cannot have a value."
                )
        elif self.value is None or self.missing_reason is not None:
            raise ValueError("A reported financial value must have a normalized value.")
        return self


class FinancialCalculationInput(FinancialSchema):
    observation_id: UUID
    company: CompanyIdentity
    period: FiscalPeriod
    metric: FinancialMetric
    reported_value: Decimal | None
    reported_unit: str
    value: Decimal | None
    unit: FinancialUnit
    unit_scale: Decimal
    currency: str | None
    accounting_basis: AccountingBasis
    source: FinancialProvenance

    @field_validator("reported_value", "value")
    @classmethod
    def require_finite_values(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("Calculation audit values must be finite decimals.")
        return value


class FinancialCalculationAudit(FinancialSchema):
    id: UUID = Field(default_factory=uuid4)
    formula: str = Field(min_length=1, max_length=500)
    method: str = "decimal_arithmetic_precision_50"
    inputs: list[FinancialCalculationInput]
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class FinancialCalculationResult(FinancialSchema):
    metric: FinancialMetric
    value: Decimal | None
    unit: FinancialUnit
    status: CalculationStatus
    reason: str | None = None
    company: CompanyIdentity | None = None
    period: FiscalPeriod | None = None
    accounting_basis: AccountingBasis | None = None
    audit: FinancialCalculationAudit

    @field_validator("value")
    @classmethod
    def require_finite_value(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("Calculated values must be finite decimals.")
        return value

    @model_validator(mode="after")
    def validate_result_status(self) -> FinancialCalculationResult:
        if (self.status == CalculationStatus.CALCULATED) != (self.value is not None):
            raise ValueError(
                "Calculated results require a value; other statuses must not have one."
            )
        return self


class YearOverYearChange(FinancialSchema):
    metric: FinancialMetric
    previous_period: FiscalPeriod
    current_period: FiscalPeriod
    percent_change: Decimal | None
    status: CalculationStatus
    reason: str | None = None
    audit: FinancialCalculationAudit

    @field_validator("percent_change")
    @classmethod
    def require_finite_change(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("Year-over-year changes must be finite decimals.")
        return value

    @model_validator(mode="after")
    def validate_result_status(self) -> YearOverYearChange:
        if (self.status == CalculationStatus.CALCULATED) != (self.percent_change is not None):
            raise ValueError(
                "Calculated changes require a value; other statuses must not have one."
            )
        return self


class FinancialTrend(FinancialSchema):
    company: CompanyIdentity
    metric: FinancialMetric
    accounting_basis: AccountingBasis
    unit: FinancialUnit
    currency: str | None
    observations: list[NormalizedFinancialObservation]
    year_over_year_changes: list[YearOverYearChange]


class CompanyComparison(FinancialSchema):
    left_company: CompanyIdentity
    right_company: CompanyIdentity
    metric: FinancialMetric
    left_period: FiscalPeriod
    right_period: FiscalPeriod
    accounting_basis: AccountingBasis
    unit: FinancialUnit
    currency: str | None
    difference: Decimal | None
    status: CalculationStatus
    reason: str | None = None
    audit: FinancialCalculationAudit

    @field_validator("difference")
    @classmethod
    def require_finite_difference(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("Company comparison differences must be finite decimals.")
        return value

    @model_validator(mode="after")
    def validate_result_status(self) -> CompanyComparison:
        if (self.status == CalculationStatus.CALCULATED) != (self.difference is not None):
            raise ValueError(
                "Calculated comparisons require a value; other statuses must not have one."
            )
        return self


class FinancialPeriodComparison(FinancialSchema):
    company: CompanyIdentity
    metric: FinancialMetric
    previous_period: FiscalPeriod
    current_period: FiscalPeriod
    accounting_basis: AccountingBasis
    unit: FinancialUnit
    currency: str | None
    difference: Decimal | None
    percent_change: Decimal | None
    status: CalculationStatus
    reason: str | None = None
    audit: FinancialCalculationAudit

    @field_validator("difference", "percent_change")
    @classmethod
    def require_finite_comparison_values(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("Financial period comparison values must be finite decimals.")
        return value


class CompanyIdentification(FinancialSchema):
    status: CompanyMatchStatus
    company: CompanyIdentity | None = None
    candidates: list[CompanyIdentity] = Field(default_factory=list)
    matched_by: str | None = None
