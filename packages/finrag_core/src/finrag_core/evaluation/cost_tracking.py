"""Timestamped model pricing, token-cost calculation, and usage persistence."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.observability import ModelUsageObservation, current_correlation_id
from finrag_core.persistence.models import ModelUsage


class ModelPrice(BaseModel):
    provider: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=200)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    input_per_million_tokens: Decimal | None
    output_per_million_tokens: Decimal | None
    effective_at: datetime
    source: str = Field(min_length=1, max_length=500)

    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="after")
    def validate_price_metadata(self) -> ModelPrice:
        if (self.input_per_million_tokens is None) != (self.output_per_million_tokens is None):
            raise ValueError("input and output price must both be known or both be unavailable")
        for value in (self.input_per_million_tokens, self.output_per_million_tokens):
            if value is not None and (not value.is_finite() or value < 0):
                raise ValueError("model prices must be finite and nonnegative")
        if self.effective_at.tzinfo is None or self.effective_at.utcoffset() is None:
            raise ValueError("pricing effective_at must be timezone-aware")
        return self


class PricingCatalog(BaseModel):
    schema_version: int = Field(ge=1)
    updated_at: datetime
    prices: list[ModelPrice] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="after")
    def validate_catalog_metadata(self) -> PricingCatalog:
        if self.updated_at.tzinfo is None or self.updated_at.utcoffset() is None:
            raise ValueError("pricing catalog updated_at must be timezone-aware")
        seen: set[tuple[str, str, datetime]] = set()
        for price in self.prices:
            key = (
                price.provider,
                price.model,
                price.effective_at.astimezone(UTC),
            )
            if key in seen:
                raise ValueError("pricing catalog contains duplicate effective prices")
            seen.add(key)
        return self

    @classmethod
    def load(cls, path: Path) -> PricingCatalog:
        if not path.exists():
            return cls(schema_version=1, updated_at=datetime.now(UTC), prices=[])
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("Could not read model pricing metadata") from error
        return cls.model_validate(payload)

    def price_for(
        self,
        *,
        provider: str,
        model: str,
        at: datetime,
    ) -> ModelPrice | None:
        if at.tzinfo is None or at.utcoffset() is None:
            raise ValueError("usage timestamp must be timezone-aware")
        eligible = [
            item
            for item in self.prices
            if item.provider == provider and item.model == model and item.effective_at <= at
        ]
        return max(eligible, key=lambda item: item.effective_at) if eligible else None


class CostEstimate(BaseModel):
    status: str
    cost: Decimal | None
    currency: str | None
    pricing_source: str | None
    pricing_effective_at: datetime | None

    model_config = ConfigDict(extra="forbid", frozen=True)


def estimate_cost(
    catalog: PricingCatalog,
    *,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    at: datetime,
) -> CostEstimate:
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("token counts must be nonnegative")
    price = catalog.price_for(provider=provider, model=model, at=at)
    if (
        price is None
        or price.input_per_million_tokens is None
        or price.output_per_million_tokens is None
    ):
        return CostEstimate(
            status="unknown",
            cost=None,
            currency=None,
            pricing_source=None,
            pricing_effective_at=None,
        )
    cost = (
        Decimal(input_tokens) * price.input_per_million_tokens
        + Decimal(output_tokens) * price.output_per_million_tokens
    ) / Decimal(1_000_000)
    return CostEstimate(
        status="free" if cost == 0 else "known",
        cost=cost.quantize(Decimal("0.00000001")),
        currency=price.currency,
        pricing_source=price.source,
        pricing_effective_at=price.effective_at,
    )


class ModelUsageRecorder:
    def __init__(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        conversation_session_id: UUID | None = None,
        pricing: PricingCatalog,
    ) -> None:
        self._session = session
        self._workspace_id = workspace_id
        self._conversation_session_id = conversation_session_id
        self._pricing = pricing

    async def __call__(self, observation: ModelUsageObservation) -> None:
        recorded_at = datetime.now(UTC)
        cost = estimate_cost(
            self._pricing,
            provider=observation.provider,
            model=observation.model,
            input_tokens=observation.input_tokens,
            output_tokens=observation.output_tokens,
            at=recorded_at,
        )
        self._session.add(
            ModelUsage(
                workspace_id=self._workspace_id,
                conversation_session_id=self._conversation_session_id,
                provider_name=observation.provider,
                model_name=observation.model,
                input_tokens=observation.input_tokens,
                output_tokens=observation.output_tokens,
                cost=cost.cost,
                cost_currency=cost.currency,
                pricing_source=cost.pricing_source,
                pricing_effective_at=cost.pricing_effective_at,
                latency_ms=Decimal(str(observation.latency_ms)),
                request_id=observation.request_id,
                correlation_id=current_correlation_id(),
            )
        )
