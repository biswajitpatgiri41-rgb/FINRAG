"""Typed, provenance-preserving outputs for document extraction."""

from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ExtractionWarningCode(StrEnum):
    MISSING_HEADERS = "missing_headers"
    AMBIGUOUS_VALUES = "ambiguous_values"
    BROKEN_TABLE_STRUCTURE = "broken_table_structure"
    OCR_UNCERTAINTY = "ocr_uncertainty"
    OCR_UNAVAILABLE = "ocr_unavailable"
    UNREADABLE_PAGE = "unreadable_page"
    INCONSISTENT_UNITS = "inconsistent_units"
    TABLE_EXTRACTION_FAILED = "table_extraction_failed"
    EMPTY_DOCUMENT = "empty_document"


class ExtractionWarning(BaseModel):
    code: ExtractionWarningCode
    message: str
    page_number: int | None = None
    table_id: UUID | None = None


class TextBlock(BaseModel):
    text: str
    bbox: tuple[float, float, float, float] | None = None
    kind: str = "text"
    heading_level: int | None = None
    source: str = "pymupdf"


class ExtractedCell(BaseModel):
    text: str
    numeric_value: Decimal | None = None


class TablePageProvenance(BaseModel):
    page_number: int = Field(ge=1)
    bbox: tuple[float, float, float, float] | None = None
    source: str
    rows: list[list[str]]
    repeated_header: bool = False
    source_location: dict[str, object] = Field(default_factory=dict)


class ExtractedTable(BaseModel):
    model_config = ConfigDict(frozen=False)

    table_id: UUID
    document_id: UUID
    document_version_id: UUID
    table_number: int = Field(ge=1)
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    page_numbers: list[int]
    title: str | None = None
    column_headers: list[str]
    row_labels: list[str]
    rows: list[list[ExtractedCell]]
    units_by_column: list[str | None]
    currency_code: str | None = None
    currency_symbol: str | None = None
    footnotes: list[str]
    provenance: list[TablePageProvenance]
    warnings: list[ExtractionWarning]
    quality_score: float = Field(ge=0, le=1)
    validation_status: str = "unverified"
    source: str


class ExtractedPage(BaseModel):
    page_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_number: int = Field(ge=1)
    text: str
    layout: list[TextBlock]
    headings: list[str]
    section_path: list[str]
    table_ids: list[UUID]
    is_scanned: bool
    ocr_confidence: float | None = Field(default=None, ge=0, le=1)
    extraction_quality: float = Field(ge=0, le=1)
    warnings: list[ExtractionWarning]


class DocumentExtraction(BaseModel):
    document_id: UUID
    document_version_id: UUID
    parser_name: str
    page_count: int = Field(ge=0)
    pages: list[ExtractedPage]
    tables: list[ExtractedTable]
    warnings: list[ExtractionWarning]
    document_metadata: dict[str, object] = Field(default_factory=dict)


class ExpectedTable(BaseModel):
    column_headers: list[str]
    rows: list[list[str]]


class TableAccuracy(BaseModel):
    matched_cells: int = Field(ge=0)
    compared_cells: int = Field(ge=1)
    accuracy: float = Field(ge=0, le=1)
