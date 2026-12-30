"""Deterministic company, fiscal-period, currency, and unit normalization."""

from __future__ import annotations

import re
import unicodedata
from calendar import monthrange
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from finrag_core.financial.arithmetic import scale_value
from finrag_core.schemas.financial import (
    CompanyIdentification,
    CompanyIdentifier,
    CompanyIdentity,
    CompanyMatchStatus,
    FinancialMetric,
    FinancialObservationInput,
    FinancialUnit,
    NormalizedFinancialObservation,
    financial_metric_unit,
)

_UNIT_SCALES = {
    "unit": Decimal(1),
    "units": Decimal(1),
    "one": Decimal(1),
    "ones": Decimal(1),
    "absolute": Decimal(1),
    "currency unit": Decimal(1),
    "currency units": Decimal(1),
    "thousand": Decimal(1_000),
    "thousands": Decimal(1_000),
    "k": Decimal(1_000),
    "lakh": Decimal(100_000),
    "lakhs": Decimal(100_000),
    "lac": Decimal(100_000),
    "lacs": Decimal(100_000),
    "million": Decimal(1_000_000),
    "millions": Decimal(1_000_000),
    "mn": Decimal(1_000_000),
    "mm": Decimal(1_000_000),
    "crore": Decimal(10_000_000),
    "crores": Decimal(10_000_000),
    "cr": Decimal(10_000_000),
    "billion": Decimal(1_000_000_000),
    "billions": Decimal(1_000_000_000),
    "bn": Decimal(1_000_000_000),
}
_CURRENCY_ALIASES = {
    "₹": "INR",
    "rs": "INR",
    "rs.": "INR",
    "rupee": "INR",
    "rupees": "INR",
    "inr": "INR",
    "us$": "USD",
    "us dollar": "USD",
    "us dollars": "USD",
    "usd": "USD",
    "€": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "pound sterling": "GBP",
    "gbp": "GBP",
    "jpy": "JPY",
    "cny": "CNY",
}


def normalize_company_name(name: str) -> str:
    """Return a punctuation-insensitive key without discarding legal-name words."""
    normalized = unicodedata.normalize("NFKC", name).casefold()
    return " ".join(
        "".join(character if character.isalnum() else " " for character in normalized).split()
    )


def normalize_company_identity(company: CompanyIdentity) -> CompanyIdentity:
    """Clean display identifiers while retaining the supplied company name."""
    return company.model_copy(
        update={
            "name": " ".join(unicodedata.normalize("NFKC", company.name).split()),
            "ticker": normalize_ticker(company.ticker) if company.ticker else None,
            "aliases": list(dict.fromkeys(" ".join(alias.split()) for alias in company.aliases)),
        }
    )


def normalize_ticker(ticker: str) -> str:
    return unicodedata.normalize("NFKC", ticker).strip().upper()


def identify_company(
    identifier: CompanyIdentifier, companies: Iterable[CompanyIdentity]
) -> CompanyIdentification:
    """Resolve exact normalized names or tickers; report ambiguity instead of guessing."""
    candidates = list(companies)
    matching = [
        company for company in candidates if company.workspace_id == identifier.workspace_id
    ]
    matched_by: str | None = None

    if identifier.ticker:
        ticker = normalize_ticker(identifier.ticker)
        matching = [
            company
            for company in matching
            if company.ticker and normalize_ticker(company.ticker) == ticker
        ]
        matched_by = "ticker"
        if identifier.exchange:
            exchange = identifier.exchange.strip().casefold()
            matching = [
                company
                for company in matching
                if company.exchange and company.exchange.strip().casefold() == exchange
            ]

    if identifier.name:
        name_key = normalize_company_name(identifier.name)
        named = [
            company
            for company in matching
            if name_key
            in {
                normalize_company_name(company.name),
                *(normalize_company_name(a) for a in company.aliases),
            }
        ]
        matching = named
        matched_by = "ticker_and_name" if identifier.ticker else "name"

    if len(matching) == 1:
        return CompanyIdentification(
            status=CompanyMatchStatus.MATCHED,
            company=matching[0],
            candidates=matching,
            matched_by=matched_by,
        )
    if matching:
        return CompanyIdentification(
            status=CompanyMatchStatus.AMBIGUOUS,
            candidates=matching,
            matched_by=matched_by,
        )
    return CompanyIdentification(status=CompanyMatchStatus.NOT_FOUND)


def normalize_currency(currency: str) -> str:
    """Normalize a known alias or three-letter code; ambiguous symbols are rejected."""
    value = unicodedata.normalize("NFKC", currency).strip().casefold()
    if not value:
        raise ValueError("Currency cannot be blank.")
    if value in {"$", "¥"}:
        raise ValueError(f"Currency symbol {currency!r} is ambiguous; provide an ISO code.")
    if value in _CURRENCY_ALIASES:
        return _CURRENCY_ALIASES[value]
    if re.fullmatch(r"[a-zA-Z]{3}", value):
        return value.upper()
    raise ValueError(f"Unsupported currency code or alias: {currency!r}.")


def _unit_key(unit: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", unit).casefold().split())


def normalize_unit(metric: FinancialMetric, unit: str) -> tuple[FinancialUnit, Decimal]:
    """Return a canonical unit and multiplier to base currency units."""
    key = _unit_key(unit).replace("_", " ")
    expected_unit = financial_metric_unit(metric)
    if expected_unit == FinancialUnit.CURRENCY:
        scale = _UNIT_SCALES.get(key)
        if scale is None:
            raise ValueError(f"Unit {unit!r} is not a supported currency scale for {metric.value}.")
        return FinancialUnit.CURRENCY, scale
    if expected_unit == FinancialUnit.CURRENCY_PER_SHARE:
        if key not in {"currency per share", "currency/share", "per share", "share"}:
            raise ValueError(f"Unit {unit!r} is not a supported earnings-per-share unit.")
        return FinancialUnit.CURRENCY_PER_SHARE, Decimal(1)
    if expected_unit == FinancialUnit.PERCENT:
        if key not in {"%", "percent", "percentage", "pct"}:
            raise ValueError(f"Unit {unit!r} is not a supported percentage unit.")
        return FinancialUnit.PERCENT, Decimal(1)
    if key not in {"ratio", "x", "times", "multiple"}:
        raise ValueError(f"Unit {unit!r} is not a supported ratio unit.")
    return FinancialUnit.RATIO, Decimal(1)


def normalize_observation(
    observation: FinancialObservationInput,
) -> NormalizedFinancialObservation:
    """Convert a reported observation to canonical units without currency conversion."""
    unit, scale = normalize_unit(observation.metric, observation.unit)
    if unit in {FinancialUnit.CURRENCY, FinancialUnit.CURRENCY_PER_SHARE}:
        if observation.currency is None:
            raise ValueError(f"{observation.metric.value} observations require a currency.")
        currency = normalize_currency(observation.currency)
    else:
        if observation.currency is not None:
            raise ValueError(
                f"{observation.metric.value} is unitless; currency must not be supplied."
            )
        currency = None

    normalized_value = (
        scale_value(observation.value, scale) if observation.value is not None else None
    )
    return NormalizedFinancialObservation(
        id=observation.id,
        company=normalize_company_identity(observation.company),
        period=observation.period,
        metric=observation.metric,
        reported_value=observation.value,
        reported_unit=observation.unit,
        value=normalized_value,
        unit=unit,
        unit_scale=scale,
        currency=currency,
        accounting_basis=observation.accounting_basis,
        source=observation.source,
        missing_reason=observation.missing_reason,
    )


def identify_fiscal_year(
    period_start: date,
    period_end: date,
    *,
    fiscal_year_end_month: int,
    fiscal_year_end_day: int,
) -> int:
    """Infer an end-year fiscal label only when the configured year-end is explicit."""
    if period_start > period_end:
        raise ValueError("Financial period start_date must not follow end_date.")
    if not 1 <= fiscal_year_end_month <= 12:
        raise ValueError("fiscal_year_end_month must be from 1 through 12.")
    last_day = monthrange(period_end.year, fiscal_year_end_month)[1]
    if not 1 <= fiscal_year_end_day <= last_day:
        raise ValueError("fiscal_year_end_day is invalid for the configured month and year.")
    if (period_end.month, period_end.day) != (fiscal_year_end_month, fiscal_year_end_day):
        raise ValueError("Period end does not match the company's configured fiscal year end.")
    duration = (period_end - period_start).days + 1
    if not 330 <= duration <= 400:
        raise ValueError("Fiscal year duration is outside the supported 330-to-400-day range.")
    return period_end.year
