"""Offline retrieval benchmark metrics over human-labeled evidence relevance."""

import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from finrag_core.evaluation.retrieval_metrics import percentile
from finrag_core.retrieval.schemas import RetrievalMode, RetrievalResponse

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetrievalBenchmarkSample:
    query: str
    relevant_chunk_ids: frozenset[UUID]
    workspace_id: UUID

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("benchmark queries must not be empty")
        if not self.relevant_chunk_ids:
            raise ValueError("each benchmark query requires at least one relevant chunk ID")


class RetrievalBenchmarkMetrics(BaseModel):
    configuration: str
    query_count: int = Field(ge=1)
    recall_at_1: float = Field(ge=0, le=1)
    recall_at_3: float = Field(ge=0, le=1)
    recall_at_5: float = Field(ge=0, le=1)
    recall_at_10: float = Field(ge=0, le=1)
    mean_reciprocal_rank: float = Field(ge=0, le=1)
    retrieval_latency_ms: float = Field(ge=0)
    reranking_latency_ms: float = Field(ge=0)
    retrieval_latency_p50_ms: float = Field(ge=0)
    retrieval_latency_p95_ms: float = Field(ge=0)
    retrieval_latency_p99_ms: float = Field(ge=0)
    failure_count: int = Field(ge=0)
    error_rate: float = Field(ge=0, le=1)
    failure_types: dict[str, int]

    model_config = ConfigDict(extra="forbid", frozen=True)


BenchmarkRetriever = Callable[
    [RetrievalBenchmarkSample, RetrievalMode, bool, int],
    Awaitable[RetrievalResponse],
]

DEFAULT_BENCHMARK_CONFIGURATIONS: tuple[tuple[RetrievalMode, bool], ...] = (
    ("bm25", False),
    ("dense", False),
    ("hybrid", False),
    ("hybrid", True),
)


async def evaluate_retrieval(
    samples: Sequence[RetrievalBenchmarkSample],
    retrieve: BenchmarkRetriever,
    *,
    configurations: Sequence[tuple[RetrievalMode, bool]] = DEFAULT_BENCHMARK_CONFIGURATIONS,
) -> list[RetrievalBenchmarkMetrics]:
    if not samples:
        raise ValueError("at least one labeled benchmark sample is required")
    if not configurations:
        raise ValueError("at least one retrieval configuration is required")
    metrics: list[RetrievalBenchmarkMetrics] = []
    for mode, rerank in configurations:
        recall_sums = {cutoff: 0.0 for cutoff in (1, 3, 5, 10)}
        reciprocal_rank_sum = 0.0
        retrieval_latency_sum = 0.0
        reranking_latency_sum = 0.0
        retrieval_latencies: list[float] = []
        failure_count = 0
        failure_types: dict[str, int] = {}
        for sample in samples:
            started = time.perf_counter()
            try:
                response = await retrieve(sample, mode, rerank, 10)
            except Exception as error:  # noqa: BLE001 - record failure type and continue the benchmark
                failure_count += 1
                failure_type = type(error).__name__
                failure_types[failure_type] = failure_types.get(failure_type, 0) + 1
                logger.error(
                    "benchmark_query_failed",
                    extra={"event": "benchmark_query_failed", "error_code": failure_type},
                )
                latency = (time.perf_counter() - started) * 1000
                retrieval_latencies.append(latency)
                retrieval_latency_sum += latency
                continue
            latency = max(
                response.diagnostics.total_latency_ms - response.diagnostics.reranking_latency_ms,
                0.0,
            )
            retrieval_latencies.append(latency)
            result_ids = [item.citation.chunk_id for item in response.evidence]
            for cutoff in recall_sums:
                found = set(result_ids[:cutoff]).intersection(sample.relevant_chunk_ids)
                recall_sums[cutoff] += len(found) / len(sample.relevant_chunk_ids)
            reciprocal_rank_sum += next(
                (
                    1 / rank
                    for rank, chunk_id in enumerate(result_ids, start=1)
                    if chunk_id in sample.relevant_chunk_ids
                ),
                0.0,
            )
            reranking_latency_sum += response.diagnostics.reranking_latency_ms
            retrieval_latency_sum += latency
        denominator = len(samples)
        configuration_name = f"{mode}_with_reranking" if rerank else mode
        metrics.append(
            RetrievalBenchmarkMetrics(
                configuration=configuration_name,
                query_count=denominator,
                recall_at_1=recall_sums[1] / denominator,
                recall_at_3=recall_sums[3] / denominator,
                recall_at_5=recall_sums[5] / denominator,
                recall_at_10=recall_sums[10] / denominator,
                mean_reciprocal_rank=reciprocal_rank_sum / denominator,
                retrieval_latency_ms=retrieval_latency_sum / denominator,
                reranking_latency_ms=reranking_latency_sum / denominator,
                retrieval_latency_p50_ms=percentile(retrieval_latencies, 0.5),
                retrieval_latency_p95_ms=percentile(retrieval_latencies, 0.95),
                retrieval_latency_p99_ms=percentile(retrieval_latencies, 0.99),
                failure_count=failure_count,
                error_rate=failure_count / denominator,
                failure_types=failure_types,
            )
        )
    return metrics
