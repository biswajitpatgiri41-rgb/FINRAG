"""Strict MCP tool input and output contracts."""

from typing import Literal
from uuid import UUID

from finrag_core.retrieval.schemas import EvidenceCitation, RetrievalFilters
from finrag_core.schemas.financial import FinancialMetric
from pydantic import BaseModel, ConfigDict, Field


class MCPInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchFinancialDocumentsInput(MCPInput):
    workspace_id: UUID
    query: str = Field(min_length=1, max_length=4000)
    limit: int = Field(default=10, ge=1, le=50)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    conversation_id: UUID | None = None


class RetrieveEvidenceInput(MCPInput):
    workspace_id: UUID
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    min_relevance: float = Field(default=0.15, ge=0, le=1)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    rerank: bool = False
    conversation_id: UUID | None = None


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


class MCPToolOutput(BaseModel):
    status: Literal["succeeded", "insufficient_evidence", "failed", "rejected"]
    tool_name: str
    data: dict[str, object]
    conversation_id: UUID | None = None
    error_code: str | None = None

    model_config = ConfigDict(extra="forbid")


__all__ = [
    "CalculateFinancialMetricsInput",
    "CompareCompaniesInput",
    "GenerateResearchReportInput",
    "GetDocumentMetadataInput",
    "MCPToolOutput",
    "RetrieveEvidenceInput",
    "SearchFinancialDocumentsInput",
    "VerifyCitationsInput",
]
