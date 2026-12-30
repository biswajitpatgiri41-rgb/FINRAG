"""Typed request, evidence, citation, and diagnostic contracts for retrieval."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

RetrievalMode = Literal["bm25", "dense", "hybrid"]


class RetrievalFilters(BaseModel):
    document_ids: list[UUID] = Field(default_factory=list, max_length=100)
    document_version_ids: list[UUID] = Field(default_factory=list, max_length=100)
    source_table_ids: list[UUID] = Field(default_factory=list, max_length=100)
    page_number_from: int | None = Field(default=None, ge=1)
    page_number_to: int | None = Field(default=None, ge=1)
    source_types: list[Literal["page_text", "table"]] = Field(default_factory=list, max_length=2)
    sections: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(
        default_factory=list,
        max_length=100,
    )

    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="after")
    def validate_filters(self) -> "RetrievalFilters":
        if len(set(self.document_ids)) != len(self.document_ids):
            raise ValueError("document_ids must not contain duplicates")
        if len(set(self.document_version_ids)) != len(self.document_version_ids):
            raise ValueError("document_version_ids must not contain duplicates")
        if len(set(self.source_table_ids)) != len(self.source_table_ids):
            raise ValueError("source_table_ids must not contain duplicates")
        if len(set(self.sections)) != len(self.sections):
            raise ValueError("sections must not contain duplicates")
        if (
            self.page_number_from is not None
            and self.page_number_to is not None
            and self.page_number_from > self.page_number_to
        ):
            raise ValueError("page_number_from must not exceed page_number_to")
        return self


class RetrievalRequest(BaseModel):
    workspace_id: UUID
    query: str = Field(min_length=1, max_length=4000)
    mode: RetrievalMode = "hybrid"
    top_k: int = Field(default=5, ge=1, le=50)
    candidate_k: int = Field(default=30, ge=1, le=200)
    min_relevance: float = Field(default=0.15, ge=0, le=1)
    filters: RetrievalFilters = Field(default_factory=RetrievalFilters)
    rerank: bool = False
    max_context_characters: int = Field(default=24000, ge=1000, le=200000)

    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="after")
    def validate_candidate_limit(self) -> "RetrievalRequest":
        if self.candidate_k < self.top_k:
            raise ValueError("candidate_k must be greater than or equal to top_k")
        return self


class EvidenceCitation(BaseModel):
    document_id: UUID
    document_version_id: UUID
    document_title: str = Field(default="document", min_length=1, max_length=500)
    document_version: int = Field(default=1, ge=1)
    chunk_id: UUID
    page_number: int = Field(ge=1)
    source_table_id: UUID | None = None
    source_type: str
    filename: str
    section: str | None = None
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")

    model_config = ConfigDict(extra="forbid", frozen=True)


class RetrievedEvidence(BaseModel):
    rank: int = Field(ge=1)
    text: str = Field(min_length=1)
    citation: EvidenceCitation
    relevance_score: float = Field(ge=0, le=1)
    bm25_score: float | None = None
    dense_score: float | None = None
    reranker_score: float | None = None
    fused_score: float | None = Field(default=None, ge=0)

    model_config = ConfigDict(extra="forbid", frozen=True)


class RetrievalDiagnostics(BaseModel):
    mode: RetrievalMode
    normalized_query: str
    bm25_candidate_count: int = Field(ge=0)
    dense_candidate_count: int = Field(ge=0)
    fused_candidate_count: int = Field(ge=0)
    reranked_candidate_count: int = Field(ge=0)
    corpus_load_latency_ms: float = Field(ge=0)
    query_embedding_latency_ms: float = Field(ge=0)
    bm25_latency_ms: float = Field(ge=0)
    dense_latency_ms: float = Field(ge=0)
    fusion_latency_ms: float = Field(ge=0)
    reranking_latency_ms: float = Field(ge=0)
    total_latency_ms: float = Field(ge=0)
    min_relevance: float = Field(ge=0, le=1)
    insufficient_reason: str | None = None

    model_config = ConfigDict(extra="forbid", frozen=True)


class RetrievalResponse(BaseModel):
    status: Literal["evidence_found", "insufficient_evidence"]
    message: str
    evidence: list[RetrievedEvidence]
    context: str
    diagnostics: RetrievalDiagnostics

    model_config = ConfigDict(extra="forbid", frozen=True)
