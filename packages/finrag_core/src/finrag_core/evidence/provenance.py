"""Evidence lineage and transformation provenance models."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from finrag_core.retrieval.schemas import EvidenceCitation


class EvidenceWarning(BaseModel):
    code: Literal[
        "unsupported_number",
        "contradictory_observation",
        "inconsistent_unit",
        "ambiguous_fiscal_period",
        "insufficient_extraction_quality",
        "citation_not_found",
        "prompt_injection_detected",
        "page_mismatch",
        "hash_mismatch",
        "missing_page",
    ]
    message: str = Field(min_length=1, max_length=1000)

    model_config = ConfigDict(extra="forbid", frozen=True)


class EvidenceConfidence(BaseModel):
    score: float = Field(ge=0, le=1)
    level: Literal["high", "medium", "low", "unverified"]
    supported_claim_count: int = Field(default=0, ge=0)
    unsupported_claim_count: int = Field(default=0, ge=0)

    model_config = ConfigDict(extra="forbid", frozen=True)


class ClaimEvidenceMapping(BaseModel):
    claim: str = Field(min_length=1, max_length=4000)
    normalized_claim: str = Field(min_length=1, max_length=4000)
    citation: EvidenceCitation
    supported: bool
    confidence: EvidenceConfidence
    warnings: list[EvidenceWarning] = Field(default_factory=list, max_length=20)

    model_config = ConfigDict(extra="forbid", frozen=True)


class EvidenceSufficiency(BaseModel):
    sufficient: bool
    verified_citation_count: int = Field(default=0, ge=0)
    unique_chunk_count: int = Field(default=0, ge=0)
    minimum_required: int = Field(default=1, ge=1)
    reason: str = Field(min_length=1, max_length=1000)

    model_config = ConfigDict(extra="forbid", frozen=True)


class EvidenceProvenance(BaseModel):
    citation: EvidenceCitation
    workspace_id: UUID
    document_status: str
    extraction_status: str
    content_hash_valid: bool
    page_reference_valid: bool
    chunk_reference_valid: bool
    table_reference_valid: bool
    verified_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    model_config = ConfigDict(extra="forbid", frozen=True)
