"""Strict MCP tool input and output contracts."""

from typing import Literal
from uuid import UUID

from finrag_core.reports.schemas import ReportFormat, ReportType
from finrag_core.retrieval.schemas import EvidenceCitation, RetrievalFilters
from finrag_core.schemas.financial import FinancialMetric
from pydantic import BaseModel, ConfigDict, Field, model_validator


class MCPInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchFinancialDocumentsInput(MCPInput):
    workspace_id: UUID
    query: str = Field(min_length=1, max_length=4000)
    limit: int = Field(default=10, ge=1, le=50)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    conversation_id: UUID | None = None


class SearchDocumentsInput(MCPInput):
    workspace_id: UUID
    query: str = Field(min_length=1, max_length=4000)
    limit: int = Field(default=10, ge=1, le=50)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)


class RetrieveEvidenceInput(MCPInput):
    workspace_id: UUID
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    min_relevance: float = Field(default=0.15, ge=0, le=1)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    rerank: bool = False
    conversation_id: UUID | None = None


class RetrieveDocumentEvidenceInput(MCPInput):
    workspace_id: UUID
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    min_relevance: float = Field(default=0.15, ge=0, le=1)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    rerank: bool = True


class CalculateFinancialMetricsInput(MCPInput):
    workspace_id: UUID
    metric: FinancialMetric
    observation_ids: list[UUID] = Field(min_length=1, max_length=20)
    conversation_id: UUID | None = None


class CompareCompaniesInput(MCPInput):
    workspace_id: UUID
    metric: FinancialMetric
    observation_ids: list[UUID] = Field(min_length=2, max_length=2)
    conversation_id: UUID | None = None


class GenerateResearchReportInput(MCPInput):
    workspace_id: UUID
    title: str = Field(min_length=1, max_length=300)
    format: Literal["brief", "detailed"] = "detailed"
    conversation_id: UUID


class VerifyCitationsInput(MCPInput):
    workspace_id: UUID
    citations: list[EvidenceCitation] = Field(min_length=1, max_length=50)
    conversation_id: UUID | None = None


class GetDocumentMetadataInput(MCPInput):
    workspace_id: UUID
    document_id: UUID


class ResearchQuestionInput(MCPInput):
    workspace_id: UUID
    query: str = Field(min_length=1, max_length=4000)
    conversation_id: UUID | None = None
    document_ids: list[UUID] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def require_unique_documents(self) -> "ResearchQuestionInput":
        if len(set(self.document_ids)) != len(self.document_ids):
            raise ValueError("document_ids must not contain duplicates")
        return self


class AnalyzeCompanyFinancialsInput(MCPInput):
    workspace_id: UUID
    company_name: str = Field(min_length=1, max_length=300)
    ticker: str | None = Field(default=None, min_length=1, max_length=32)
    fiscal_year: int | None = Field(default=None, ge=1, le=9999)
    fiscal_quarter: int | None = Field(default=None, ge=1, le=4)
    document_ids: list[UUID] = Field(default_factory=list, max_length=100)
    conversation_id: UUID | None = None
    query: str | None = Field(default=None, min_length=1, max_length=4000)

    @model_validator(mode="after")
    def require_unique_documents(self) -> "AnalyzeCompanyFinancialsInput":
        if len(set(self.document_ids)) != len(self.document_ids):
            raise ValueError("document_ids must not contain duplicates")
        return self


class CompareFinancialPeriodsInput(MCPInput):
    workspace_id: UUID
    metric: FinancialMetric
    observation_ids: list[UUID] = Field(min_length=2, max_length=2)
    conversation_id: UUID | None = None


class CalculateFinancialRatiosInput(MCPInput):
    workspace_id: UUID
    metric: FinancialMetric
    observation_ids: list[UUID] = Field(min_length=1, max_length=20)
    conversation_id: UUID | None = None

    @model_validator(mode="after")
    def require_ratio_metric(self) -> "CalculateFinancialRatiosInput":
        ratio_metrics = {
            FinancialMetric.OPERATING_MARGIN,
            FinancialMetric.NET_PROFIT_MARGIN,
            FinancialMetric.EBITDA_MARGIN,
            FinancialMetric.CURRENT_RATIO,
            FinancialMetric.DEBT_TO_EQUITY_RATIO,
            FinancialMetric.RETURN_ON_EQUITY,
            FinancialMetric.RETURN_ON_ASSETS,
            FinancialMetric.REVENUE_GROWTH,
        }
        if self.metric not in ratio_metrics:
            raise ValueError("metric must be a supported financial ratio or growth metric")
        if len(set(self.observation_ids)) != len(self.observation_ids):
            raise ValueError("observation_ids must not contain duplicates")
        return self


class GenerateReportInput(MCPInput):
    workspace_id: UUID
    conversation_id: UUID
    title: str = Field(min_length=1, max_length=300)
    report_type: ReportType
    formats: list[ReportFormat] = Field(min_length=1, max_length=3)
    custom_focus: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_report_options(self) -> "GenerateReportInput":
        from finrag_core.reports.schemas import ReportCreateOptions

        ReportCreateOptions(
            title=self.title,
            report_type=self.report_type,
            formats=self.formats,
            custom_focus=self.custom_focus,
        )
        return self


class GetReportStatusInput(MCPInput):
    workspace_id: UUID
    report_id: UUID


class ListWorkspaceDocumentsInput(MCPInput):
    workspace_id: UUID
    limit: int = Field(default=100, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class MCPToolOutput(BaseModel):
    status: Literal["succeeded", "insufficient_evidence", "failed", "rejected"]
    tool_name: str
    data: dict[str, object]
    conversation_id: UUID | None = None
    error_code: str | None = None

    model_config = ConfigDict(extra="forbid")


__all__ = [
    "AnalyzeCompanyFinancialsInput",
    "CalculateFinancialMetricsInput",
    "CalculateFinancialRatiosInput",
    "CompareCompaniesInput",
    "CompareFinancialPeriodsInput",
    "GenerateReportInput",
    "GenerateResearchReportInput",
    "GetDocumentMetadataInput",
    "GetReportStatusInput",
    "ListWorkspaceDocumentsInput",
    "MCPToolOutput",
    "ResearchQuestionInput",
    "RetrieveDocumentEvidenceInput",
    "RetrieveEvidenceInput",
    "SearchDocumentsInput",
    "SearchFinancialDocumentsInput",
    "VerifyCitationsInput",
]
