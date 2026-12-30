from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from finrag_core.evaluation.answer_metrics import (
    CitationReference,
    ExpectedNumber,
    citation_correctness,
    numerical_correctness,
    score_answer,
)
from finrag_core.evaluation.cost_tracking import (
    ModelPrice,
    PricingCatalog,
    estimate_cost,
)
from finrag_core.evaluation.dataset import load_golden_dataset
from finrag_core.evaluation.retrieval_metrics import percentile, score_rankings
from finrag_core.evaluation.run_dataset import run_bm25_golden_benchmark
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import (
    Base,
    ConversationSession,
    ModelUsage,
    User,
    Workspace,
)
from finrag_core.persistence.usage import ModelUsageRepository
from sqlalchemy.ext.asyncio import AsyncSession


def test_golden_dataset_has_resolvable_synthetic_provenance() -> None:
    dataset = load_golden_dataset()
    assert dataset.license == "CC0-1.0"
    assert len(dataset.documents) == 2
    assert len(dataset.cases) == 4
    assert all(document.synthetic for document in dataset.documents)
    assert (
        next(case for case in dataset.cases if not case.evidence_sufficient).expected_sources == []
    )


def test_answer_metrics_check_numbers_units_periods_and_citations() -> None:
    expected = ExpectedNumber(
        metric="revenue",
        value=Decimal(650),
        unit="crore",
        currency="INR",
        period="FY2025",
    )
    assert numerical_correctness([expected], "Revenue was INR 650 crore in FY2025.") == 1
    assert numerical_correctness([expected], "Revenue was 650 crore in FY2024.") == 0
    assert numerical_correctness([expected], "Revenue was 650 crore in FY2025 (USD).") == 0

    citation = CitationReference(
        document_id="report-a",
        document_version=2,
        page_number=8,
    )
    assert citation_correctness([citation], [citation]) == 1
    assert citation_correctness([citation], []) == 0
    assert citation_correctness([citation], [citation.model_copy(update={"page_number": 9})]) == 0


def test_deterministic_answer_quality_scores_all_requested_dimensions() -> None:
    case = next(
        item
        for item in load_golden_dataset().cases
        if item.case_id == "northstar-revenue-growth-fy2025"
    )
    result = score_answer(
        case,
        answer=case.expected_answer,
        contexts=case.expected_evidence_passages,
        citations=case.expected_sources,
        evidence_sufficient=True,
    )
    assert result.answer_relevance == 1
    assert result.citation_correctness == 1
    assert result.numerical_correctness == 1
    assert result.evidence_sufficiency == 1
    assert result.metric_method == "deterministic_lexical_and_structural"


def test_rank_metrics_use_nearest_rank_latency_percentiles() -> None:
    assert percentile([9, 1, 5, 3], 0.5) == 3
    metrics = score_rankings(
        [["a", "x", "b"], [], ["c"]],
        [{"a", "b"}, {"z"}, {"c"}],
        [1.0, 2.0, 9.0],
    )
    assert metrics.query_count == 3
    assert metrics.recall_at_1 == pytest.approx(0.5)
    assert metrics.recall_at_3 == pytest.approx(2 / 3)
    assert metrics.mean_reciprocal_rank == pytest.approx(2 / 3)
    assert metrics.latency_p50_ms == 2
    assert metrics.latency_p95_ms == 9


def test_offline_benchmark_reports_only_measured_bm25_arm() -> None:
    report = run_bm25_golden_benchmark()
    assert report.synthetic_only
    assert report.measured_configuration == "bm25_golden_v1_top_10"
    assert report.labeled_query_count == 3
    assert report.retrieval.recall_at_10 == 1
    assert report.evidence_sufficiency_accuracy >= 0.75
    assert all(
        item.status == "measured" for item in report.experiments if item.experiment_id == "bm25"
    )
    assert all(
        item.status == "not_run" for item in report.experiments if item.experiment_id != "bm25"
    )
    assert report.answer_quality_status == "not_run_no_generated_system_answers"


def test_model_cost_requires_effective_timestamped_price() -> None:
    price = ModelPrice(
        provider="nvidia",
        model="synthetic-model",
        currency="USD",
        input_per_million_tokens=Decimal(2),
        output_per_million_tokens=Decimal(4),
        effective_at=datetime(2026, 12, 1, tzinfo=UTC),
        source="operator-configured pricing metadata",
    )
    catalog = PricingCatalog(
        schema_version=1,
        updated_at=datetime(2026, 12, 2, tzinfo=UTC),
        prices=[price],
    )
    known = estimate_cost(
        catalog,
        provider="nvidia",
        model="synthetic-model",
        input_tokens=100_000,
        output_tokens=50_000,
        at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    unknown = estimate_cost(
        catalog,
        provider="nvidia",
        model="not-listed",
        input_tokens=100_000,
        output_tokens=50_000,
        at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    before_effective_date = estimate_cost(
        catalog,
        provider="nvidia",
        model="synthetic-model",
        input_tokens=100_000,
        output_tokens=50_000,
        at=datetime(2026, 11, 30, tzinfo=UTC),
    )
    free_catalog = catalog.model_copy(
        update={
            "prices": [
                price.model_copy(
                    update={
                        "input_per_million_tokens": Decimal(0),
                        "output_per_million_tokens": Decimal(0),
                    }
                )
            ]
        }
    )
    free = estimate_cost(
        free_catalog,
        provider="nvidia",
        model="synthetic-model",
        input_tokens=100_000,
        output_tokens=50_000,
        at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    assert known.cost == Decimal("0.40000000")
    assert known.status == "known"
    assert unknown.status == before_effective_date.status == "unknown"
    assert unknown.cost is before_effective_date.cost is None
    assert free.cost == 0
    assert free.status == "free"


@pytest_asyncio.fixture
async def usage_session(tmp_path: Path):
    database = Database(f"sqlite+aiosqlite:///{(tmp_path / 'usage.db').as_posix()}")
    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with database.session_factory() as session:
        yield session
    await database.dispose()


@pytest.mark.asyncio
async def test_workspace_usage_summary_is_tenant_scoped_and_cost_honest(
    usage_session: AsyncSession,
) -> None:
    user = User(email="usage-owner@example.test", display_name="Usage Owner")
    first_workspace = Workspace(owner=user, name="Usage One", slug="usage-one")
    second_workspace = Workspace(owner=user, name="Usage Two", slug="usage-two")
    usage_session.add_all([user, first_workspace, second_workspace])
    await usage_session.flush()
    conversation = ConversationSession(
        workspace_id=first_workspace.id,
        owner_user_id=user.id,
        title="Usage session",
    )
    usage_session.add(conversation)
    await usage_session.flush()
    effective_at = datetime.now(UTC) - timedelta(hours=1)
    usage_session.add_all(
        [
            ModelUsage(
                workspace_id=first_workspace.id,
                conversation_session_id=conversation.id,
                provider_name="nvidia",
                model_name="model-a",
                input_tokens=100,
                output_tokens=50,
                cost=Decimal("0.0004"),
                cost_currency="USD",
                pricing_source="operator-configured",
                pricing_effective_at=effective_at,
                latency_ms=Decimal("120.5"),
                request_id="provider-request-1",
                correlation_id="correlation-0001",
            ),
            ModelUsage(
                workspace_id=first_workspace.id,
                conversation_session_id=conversation.id,
                provider_name="nvidia",
                model_name="model-b",
                input_tokens=80,
                output_tokens=20,
                cost=None,
                cost_currency=None,
                pricing_source=None,
                pricing_effective_at=None,
                latency_ms=Decimal(90),
                request_id="provider-request-2",
                correlation_id="correlation-0002",
            ),
            ModelUsage(
                workspace_id=second_workspace.id,
                provider_name="nvidia",
                model_name="model-private",
                input_tokens=1000,
                output_tokens=1000,
                cost=None,
            ),
        ]
    )
    await usage_session.commit()

    summary = await ModelUsageRepository().summarize(
        usage_session,
        workspace_id=first_workspace.id,
        since=datetime.now(UTC) - timedelta(days=1),
    )
    assert summary.request_count == 2
    assert summary.total_tokens == 250
    assert summary.unpriced_request_count == 1
    assert summary.cost_total is None
    assert summary.pricing_status == "partial"
    assert len(summary.by_model) == 2
    assert len(summary.by_session) == 2
    assert all(item.model != "model-private" for item in summary.by_model)
