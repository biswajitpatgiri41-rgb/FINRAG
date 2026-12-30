"""Recall@K, MRR, latency, and error-rate metrics."""

from __future__ import annotations

import math
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field


class RetrievalQualityMetrics(BaseModel):
    query_count: int = Field(ge=1)
    recall_at_1: float = Field(ge=0, le=1)
    recall_at_3: float = Field(ge=0, le=1)
    recall_at_5: float = Field(ge=0, le=1)
    recall_at_10: float = Field(ge=0, le=1)
    mean_reciprocal_rank: float = Field(ge=0, le=1)
    latency_p50_ms: float = Field(ge=0)
    latency_p95_ms: float = Field(ge=0)
    latency_p99_ms: float = Field(ge=0)
    error_rate: float = Field(ge=0, le=1)

    model_config = ConfigDict(extra="forbid", frozen=True)


def percentile(values: Sequence[float], quantile: float) -> float:
    if not values:
        raise ValueError("percentiles require at least one observation")
    if not 0 < quantile <= 1:
        raise ValueError("quantile must be greater than 0 and at most 1")
    ordered = sorted(values)
    index = max(math.ceil(quantile * len(ordered)) - 1, 0)
    return ordered[index]


def score_rankings(
    rankings: Sequence[Sequence[str]],
    relevant_ids: Sequence[set[str]],
    latency_ms: Sequence[float],
    *,
    failed_queries: int = 0,
) -> RetrievalQualityMetrics:
    if not rankings or len(rankings) != len(relevant_ids) or len(rankings) != len(latency_ms):
        raise ValueError("rankings, relevance labels, and latency must have equal nonzero lengths")
    if not 0 <= failed_queries <= len(rankings):
        raise ValueError("failed_queries must be between zero and query count")
    if any(value < 0 or not math.isfinite(value) for value in latency_ms):
        raise ValueError("latency observations must be finite and nonnegative")
    labeled_indexes = [index for index, values in enumerate(relevant_ids) if values]
    if not labeled_indexes:
        raise ValueError("at least one query must have a relevant result")

    recalls: dict[int, float] = {}
    for cutoff in (1, 3, 5, 10):
        recalls[cutoff] = sum(
            len(set(rankings[index][:cutoff]) & relevant_ids[index]) / len(relevant_ids[index])
            for index in labeled_indexes
        ) / len(labeled_indexes)
    reciprocal_ranks = []
    for index in labeled_indexes:
        first_relevant = next(
            (
                rank
                for rank, item in enumerate(rankings[index], start=1)
                if item in relevant_ids[index]
            ),
            None,
        )
        reciprocal_ranks.append(1 / first_relevant if first_relevant else 0.0)
    return RetrievalQualityMetrics(
        query_count=len(rankings),
        recall_at_1=recalls[1],
        recall_at_3=recalls[3],
        recall_at_5=recalls[5],
        recall_at_10=recalls[10],
        mean_reciprocal_rank=sum(reciprocal_ranks) / len(reciprocal_ranks),
        latency_p50_ms=percentile(latency_ms, 0.50),
        latency_p95_ms=percentile(latency_ms, 0.95),
        latency_p99_ms=percentile(latency_ms, 0.99),
        error_rate=failed_queries / len(rankings),
    )
