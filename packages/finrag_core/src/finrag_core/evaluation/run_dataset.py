"""Run the measured, offline BM25 arm against the versioned synthetic dataset."""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from finrag_core.evaluation.dataset import GoldenDataset, load_golden_dataset
from finrag_core.evaluation.experiments import load_experiment_plan
from finrag_core.evaluation.retrieval_metrics import RetrievalQualityMetrics, score_rankings
from finrag_core.retrieval.bm25 import BM25Document, BM25Index

_BENCHMARK_WORKSPACE_ID = UUID("00000000-0000-4000-8000-000000000001")


class GoldenCaseResult(BaseModel):
    case_id: str
    expected_evidence_sufficient: bool
    retrieved_chunk_ids: list[UUID]
    retrieved_source_ids: list[str]
    evidence_sufficiency_correct: bool
    retrieval_latency_ms: float = Field(ge=0)

    model_config = ConfigDict(extra="forbid", frozen=True)


class ExperimentStatus(BaseModel):
    experiment_id: str
    status: str
    reason: str | None = None

    model_config = ConfigDict(extra="forbid", frozen=True)


class GoldenBenchmarkReport(BaseModel):
    report_schema_version: int
    dataset_name: str
    dataset_version: str
    dataset_license: str
    synthetic_only: bool
    measured_at: datetime
    measured_configuration: str
    indexed_chunk_count: int
    labeled_query_count: int
    retrieval: RetrievalQualityMetrics
    evidence_sufficiency_accuracy: float = Field(ge=0, le=1)
    cases: list[GoldenCaseResult]
    experiments: list[ExperimentStatus]
    answer_quality_status: str
    limitations: list[str]

    model_config = ConfigDict(extra="forbid", frozen=True)


def _index_documents(dataset: GoldenDataset) -> tuple[BM25Document, ...]:
    result: list[BM25Document] = []
    for document in dataset.documents:
        for page in document.pages:
            for chunk in page.chunks:
                result.append(
                    BM25Document(
                        workspace_id=_BENCHMARK_WORKSPACE_ID,
                        chunk_id=chunk.chunk_id,
                        document_id=document.document_id,
                        document_version_id=UUID(
                            int=document.document_id.int ^ document.document_version
                        ),
                        page_number=page.page_number,
                        section=None,
                        source_type="page_text",
                        text=chunk.text,
                        metadata={"title": document.title},
                    )
                )
    return tuple(result)


def run_bm25_golden_benchmark(dataset: GoldenDataset | None = None) -> GoldenBenchmarkReport:
    golden = dataset or load_golden_dataset()
    documents = _index_documents(golden)
    index = BM25Index(workspace_id=_BENCHMARK_WORKSPACE_ID, documents=list(documents))
    cases: list[GoldenCaseResult] = []
    rankings: list[list[str]] = []
    relevant_ids: list[set[str]] = []
    latencies: list[float] = []
    correct_sufficiency = 0
    labeled_count = 0

    for case in golden.cases:
        expected_chunks = {
            chunk.chunk_id
            for document in golden.documents
            for page in document.pages
            if any(
                source.document_id == str(document.document_id)
                and source.document_version == document.document_version
                and source.page_number == page.page_number
                for source in case.expected_sources
            )
            for chunk in page.chunks
            if chunk.text in case.expected_evidence_passages
        }
        started = time.perf_counter()
        hits = index.search(case.question, limit=10)
        latency_ms = (time.perf_counter() - started) * 1000
        ranked_ids = [hit.document.chunk_id for hit in hits]
        retrieved_sources = [
            f"{hit.document.document_id}:{hit.document.page_number}" for hit in hits
        ]
        actual_sufficient = bool(set(ranked_ids) & expected_chunks)
        correct_sufficiency += int(actual_sufficient is case.evidence_sufficient)
        if expected_chunks:
            labeled_count += 1
        rankings.append([str(value) for value in ranked_ids])
        relevant_ids.append({str(value) for value in expected_chunks})
        latencies.append(latency_ms)
        cases.append(
            GoldenCaseResult(
                case_id=case.case_id,
                expected_evidence_sufficient=case.evidence_sufficient,
                retrieved_chunk_ids=ranked_ids,
                retrieved_source_ids=retrieved_sources,
                evidence_sufficiency_correct=actual_sufficient is case.evidence_sufficient,
                retrieval_latency_ms=latency_ms,
            )
        )

    plan = load_experiment_plan()
    experiment_statuses = [
        ExperimentStatus(
            experiment_id=item.experiment_id,
            status="measured" if item.experiment_id == "bm25" else "not_run",
            reason=(
                None
                if item.experiment_id == "bm25"
                else "Offline golden runner executes the BM25 arm only; live retrieval, verification, "
                "provider, and orchestration services were not supplied."
            ),
        )
        for item in plan.experiments
    ]
    return GoldenBenchmarkReport(
        report_schema_version=1,
        dataset_name=golden.dataset_name,
        dataset_version=golden.version,
        dataset_license=golden.license,
        synthetic_only=all(document.synthetic for document in golden.documents),
        measured_at=datetime.now(UTC),
        measured_configuration="bm25_golden_v1_top_10",
        indexed_chunk_count=len(documents),
        labeled_query_count=labeled_count,
        retrieval=score_rankings(rankings, relevant_ids, latencies),
        evidence_sufficiency_accuracy=correct_sufficiency / len(golden.cases),
        cases=cases,
        experiments=experiment_statuses,
        answer_quality_status="not_run_no_generated_system_answers",
        limitations=[
            "Results measure the local rank-bm25 algorithm on original synthetic passages only.",
            "Dense, hybrid, reranking, evidence-verification, and agentic arms require live FINRAG services and were not run.",
            "RAGAS answer-quality metrics require generated system answers and an explicitly configured evaluator; neither was used.",
            "Latency is a single-process local measurement and is not representative of production p50/p95/p99.",
        ],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("evaluation_reports") / "synthetic_golden_bm25.json",
    )
    arguments = parser.parse_args()
    report = run_bm25_golden_benchmark()
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(
        json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"Measured {report.measured_configuration}: {report.labeled_query_count} labeled queries; "
        f"Recall@10={report.retrieval.recall_at_10:.3f}; "
        f"MRR={report.retrieval.mean_reciprocal_rank:.3f}; "
        f"evidence sufficiency accuracy={report.evidence_sufficiency_accuracy:.3f}"
    )
    print(f"Report: {arguments.output.resolve()}")


if __name__ == "__main__":
    main()
