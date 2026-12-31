"""Typed state, tool arguments, and outputs for bounded research workflows."""

from __future__ import annotations

from typing import Literal, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from finrag_core.retrieval.schemas import EvidenceCitation, RetrievalFilters
from finrag_core.schemas.financial import FinancialMetric

ToolName = Literal[
    "search_documents",
    "retrieve_evidence",
    "search_financial_observations",
    "calculate_financial_metrics",
    "compare_financial_periods",
    "compare_companies",
    "verify_citations",
    "generate_research_report",
]


class StrictToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchDocumentsArguments(StrictToolArguments):
    query: str = Field(min_length=1, max_length=4000)
    limit: int = Field(default=10, ge=1, le=50)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)


class RetrieveEvidenceArguments(StrictToolArguments):
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    min_relevance: float = Field(default=0.15, ge=0, le=1)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    rerank: bool = True


class SearchFinancialObservationsArguments(StrictToolArguments):
    company_query: str = Field(min_length=1, max_length=300)
    metrics: list[FinancialMetric] = Field(min_length=1, max_length=10)
    fiscal_year: int | None = Field(default=None, ge=1, le=9999)
    fiscal_quarter: int | None = Field(default=None, ge=1, le=4)
    limit: int = Field(default=20, ge=1, le=100)


class CalculateFinancialMetricsArguments(StrictToolArguments):
    metric: FinancialMetric
    observation_ids: list[UUID] = Field(min_length=1, max_length=20)


class CompareFinancialPeriodsArguments(StrictToolArguments):
    metric: FinancialMetric
    observation_ids: list[UUID] = Field(min_length=2, max_length=2)


class CompareCompaniesArguments(StrictToolArguments):
    metric: FinancialMetric
    observation_ids: list[UUID] = Field(min_length=2, max_length=2)


class VerifyCitationsArguments(StrictToolArguments):
    citations: list[EvidenceCitation] = Field(min_length=1, max_length=100)


class GenerateResearchReportArguments(StrictToolArguments):
    title: str = Field(min_length=1, max_length=300)
    format: Literal["brief", "detailed"] = "detailed"


TOOL_ARGUMENT_SCHEMAS: dict[str, type[StrictToolArguments]] = {
    "search_documents": SearchDocumentsArguments,
    "retrieve_evidence": RetrieveEvidenceArguments,
    "search_financial_observations": SearchFinancialObservationsArguments,
    "calculate_financial_metrics": CalculateFinancialMetricsArguments,
    "compare_financial_periods": CompareFinancialPeriodsArguments,
    "compare_companies": CompareCompaniesArguments,
    "verify_citations": VerifyCitationsArguments,
    "generate_research_report": GenerateResearchReportArguments,
}


class QueryUnderstanding(BaseModel):
    intent: str = Field(min_length=1, max_length=1000)
    requested_facts: list[str] = Field(default_factory=list, max_length=20)
    requires_documents: bool
    requires_financial_calculation: bool
    requires_company_comparison: bool
    requires_citation_verification: bool = True
    needs_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=1000)


class PlannedResearchTask(BaseModel):
    tool: ToolName
    purpose: str = Field(min_length=1, max_length=500)


class ResearchPlan(BaseModel):
    tasks: list[PlannedResearchTask] = Field(max_length=6)
    rationale: str = Field(min_length=1, max_length=2000)


class ResearchToolResult(BaseModel):
    status: Literal["succeeded", "insufficient_evidence"]
    summary: str = Field(min_length=1, max_length=10000)
    data: dict[str, object] = Field(default_factory=dict)
    citations: list[EvidenceCitation] = Field(default_factory=list, max_length=100)
    verified_citations: list[EvidenceCitation] = Field(default_factory=list, max_length=100)
    insufficient_evidence: bool = False

    model_config = ConfigDict(extra="forbid")


class ToolExecutionRecord(BaseModel):
    tool_call_id: str = Field(min_length=1, max_length=256)
    tool_name: str = Field(min_length=1, max_length=128)
    status: Literal["succeeded", "insufficient_evidence", "failed", "rejected"]
    arguments: dict[str, object] = Field(default_factory=dict)
    result: ResearchToolResult | None = None
    error_code: str | None = Field(default=None, max_length=100)
    duration_ms: int = Field(default=0, ge=0)


class ResearchState(TypedDict, total=False):
    query: str
    messages: list[dict[str, object]]
    understanding: dict[str, object]
    plan: dict[str, object]
    pending_calls: list[dict[str, object]]
    iteration_count: int
    tool_call_count: int
    tool_history: list[dict[str, object]]
    pending_results: dict[str, dict[str, object]]
    final_answer: str
    verified_citations: list[dict[str, object]]
    response_status: Literal["completed", "insufficient_evidence", "interrupted"]
    limit_reached: bool
    clarification_question: str | None
    supervisor_complete: bool
    model_provider: str
    model_name: str


class ResearchRunResult(BaseModel):
    conversation_id: UUID
    status: Literal["completed", "insufficient_evidence", "interrupted"]
    answer: str | None = None
    tool_history: list[ToolExecutionRecord]
    verified_citations: list[EvidenceCitation]
    iterations: int = Field(ge=0)
    model_provider: str
    model_name: str | None = None

    model_config = ConfigDict(extra="forbid")
