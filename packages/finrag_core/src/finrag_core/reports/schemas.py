"""Typed report requests, evidence references, financial data, and job status."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from finrag_core.retrieval.schemas import EvidenceCitation


class ReportType(StrEnum):
    COMPANY_OVERVIEW = "company_overview"
    ANNUAL_PERFORMANCE = "annual_performance"
    QUARTERLY_PERFORMANCE = "quarterly_performance"
    RATIO_ANALYSIS = "ratio_analysis"
    PROFITABILITY = "profitability"
    CASH_FLOW = "cash_flow"
    BALANCE_SHEET = "balance_sheet"
    PEER_COMPARISON = "peer_comparison"
    EARNINGS_CALL = "earnings_call"
    RISK_ASSESSMENT = "risk_assessment"
    CUSTOM = "custom"


class ReportFormat(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"


class ReportStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ReportCreateOptions(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    report_type: ReportType
    formats: list[ReportFormat] = Field(min_length=1, max_length=3)
    custom_focus: str | None = Field(default=None, max_length=2000)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_options(self) -> ReportCreateOptions:
        self.title = " ".join(self.title.split())
        if not self.title:
            raise ValueError("Report title cannot be blank.")
        if len(set(self.formats)) != len(self.formats):
            raise ValueError("Report formats must not contain duplicates.")
        if self.custom_focus is not None:
            self.custom_focus = " ".join(self.custom_focus.split()) or None
        if self.report_type == ReportType.CUSTOM and not self.custom_focus:
            raise ValueError("Custom reports require a focus description.")
        return self


class ReportCitation(BaseModel):
    reference: int = Field(ge=1)
    citation: EvidenceCitation
    excerpt: str | None = Field(default=None, max_length=3000)

    model_config = ConfigDict(extra="forbid")


class ReportCalculationInput(BaseModel):
    metric: str = Field(min_length=1, max_length=100)
    reported_value: str | None = Field(default=None, max_length=100)
    reported_unit: str = Field(min_length=1, max_length=80)
    normalized_value: str | None = Field(default=None, max_length=100)
    normalized_unit: str = Field(min_length=1, max_length=80)
    currency: str | None = Field(default=None, max_length=3)
    period: str = Field(min_length=1, max_length=100)
    accounting_basis: str = Field(min_length=1, max_length=40)
    citation_references: list[int] = Field(default_factory=list, max_length=100)

    model_config = ConfigDict(extra="forbid")


class ReportFinancialFact(BaseModel):
    classification: Literal["reported", "calculated"]
    metric: str = Field(min_length=1, max_length=100)
    reported_value: str | None = Field(default=None, max_length=100)
    reported_unit: str | None = Field(default=None, max_length=80)
    normalized_value: str | None = Field(default=None, max_length=100)
    normalized_unit: str = Field(min_length=1, max_length=80)
    currency: str | None = Field(default=None, max_length=3)
    period: str = Field(min_length=1, max_length=100)
    accounting_basis: str = Field(min_length=1, max_length=40)
    formula: str | None = Field(default=None, max_length=500)
    inputs: list[ReportCalculationInput] = Field(default_factory=list, max_length=20)
    citation_references: list[int] = Field(default_factory=list, max_length=100)
    status: str = Field(default="reported", max_length=40)

    model_config = ConfigDict(extra="forbid")


class ReportSection(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=20000)
    citation_references: list[int] = Field(default_factory=list, max_length=100)

    model_config = ConfigDict(extra="forbid")


class FinancialResearchReport(BaseModel):
    report_id: UUID
    title: str = Field(min_length=1, max_length=300)
    report_type: ReportType
    generated_at: datetime
    company_names: list[str] = Field(default_factory=list, max_length=20)
    reporting_periods: list[str] = Field(default_factory=list, max_length=50)
    scope_note: str | None = Field(default=None, max_length=2000)
    executive_summary: str = Field(min_length=1, max_length=20000)
    methodology: str = Field(min_length=1, max_length=4000)
    financial_highlights: list[ReportFinancialFact] = Field(default_factory=list, max_length=200)
    analysis_sections: list[ReportSection] = Field(default_factory=list, max_length=100)
    risks_and_observations: list[ReportSection] = Field(default_factory=list, max_length=100)
    limitations: list[str] = Field(min_length=1, max_length=50)
    citations: list[ReportCitation] = Field(min_length=1, max_length=100)
    appendix: list[str] = Field(default_factory=list, max_length=200)

    model_config = ConfigDict(extra="forbid")


class ReportFormatStatus(BaseModel):
    format: ReportFormat
    byte_size: int | None = Field(default=None, ge=0)
    checksum_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    model_config = ConfigDict(extra="forbid")


class ReportRead(BaseModel):
    id: UUID
    workspace_id: UUID
    conversation_id: UUID
    title: str
    report_type: ReportType
    status: ReportStatus
    requested_formats: list[ReportFormat]
    available_formats: list[ReportFormatStatus] = Field(default_factory=list)
    attempt_count: int = Field(ge=0)
    failure_code: str | None = Field(default=None, max_length=80)
    created_at: datetime
    generated_at: datetime | None = None

    model_config = ConfigDict(extra="forbid")
