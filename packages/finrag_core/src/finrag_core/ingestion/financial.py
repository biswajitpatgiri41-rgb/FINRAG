"""Bounded extraction adapters for financial tabular and text documents."""

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import PurePath
from uuid import UUID, uuid5
from xml.etree import ElementTree

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from finrag_core.documents.validation import DocumentFormat

from .ocr import OCRBackend
from .pdf import (
    DoclingLayoutAnalyzer,
    PDFExtractionSettings,
    _currency_and_units,
    _parse_number,
    extract_pdf,
)
from .schemas import (
    DocumentExtraction,
    ExtractedCell,
    ExtractedPage,
    ExtractedTable,
    ExtractionWarning,
    ExtractionWarningCode,
    TablePageProvenance,
    TextBlock,
)

MAX_WORKBOOK_SHEETS = 32
MAX_WORKSHEET_ROWS = 100_000
MAX_WORKSHEET_COLUMNS = 256
MAX_WORKBOOK_CELLS = 500_000
MAX_TEXT_DOCUMENT_BYTES = 50 * 1024 * 1024
MAX_DOCX_XML_BYTES = 128 * 1024 * 1024

_FISCAL_PERIOD = re.compile(
    r"\b(?:FY\s*|fiscal\s+year\s+(?:ended\s+)?)"
    r"((?:19|20)\d{2}(?:\s*[-/–]\s*(?:(?:19|20)?\d{2}))?)\b",
    re.IGNORECASE,
)
_QUARTER = re.compile(r"\b(?:Q[1-4]\s*(?:FY\s*)?(?:19|20)?\d{2}|(?:Q[1-4]))\b", re.IGNORECASE)

_CLASSIFICATION_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "annual_report",
        ("annual report", "annual accounts", "form 10-k", "annual report and accounts"),
    ),
    (
        "quarterly_financial_statement",
        ("quarterly results", "quarterly financial statements", "quarter ended"),
    ),
    ("earnings_call_transcript", ("earnings call", "conference call transcript")),
    ("rbi_publication", ("reserve bank of india", "rbi bulletin", "rbi monetary policy")),
    ("financial_research", ("equity research", "investment research", "analyst report")),
)


@dataclass(frozen=True)
class FinancialExtractionSettings:
    max_sheets: int = MAX_WORKBOOK_SHEETS
    max_rows_per_sheet: int = MAX_WORKSHEET_ROWS
    max_columns: int = MAX_WORKSHEET_COLUMNS
    max_cells: int = MAX_WORKBOOK_CELLS

    def __post_init__(self) -> None:
        if min(self.max_sheets, self.max_rows_per_sheet, self.max_columns, self.max_cells) < 1:
            raise ValueError("Spreadsheet extraction limits must be positive")


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value).strip()


def _rows_to_table(
    raw_rows: list[list[str]],
    *,
    document_id: UUID,
    document_version_id: UUID,
    page_number: int,
    table_number: int,
    title: str,
    source: str,
    source_location: dict[str, object],
) -> ExtractedTable:
    nonempty_rows = [row for row in raw_rows if any(value.strip() for value in row)]
    if not nonempty_rows:
        raise ValueError("The financial dataset contains no populated rows")

    width = max(len(row) for row in nonempty_rows)
    normalized_rows = [(row + [""] * width)[:width] for row in nonempty_rows]
    first_row = normalized_rows[0]
    first_value, _ = _parse_number(first_row[0]) if first_row else (None, False)
    has_header = bool(first_row and first_row[0].strip() and first_value is None)
    headers = first_row if has_header else [f"Column {index + 1}" for index in range(width)]
    body_rows = normalized_rows[1:] if has_header else normalized_rows
    warnings: list[ExtractionWarning] = []
    if not has_header:
        warnings.append(
            ExtractionWarning(
                code=ExtractionWarningCode.MISSING_HEADERS,
                message="No explicit header row was detected; generated column labels are used.",
                page_number=page_number,
            )
        )

    context = "\n".join([title, *headers, *(value for row in body_rows for value in row)])
    currency_code, currency_symbol, units, inconsistent_units = _currency_and_units(
        context, headers, body_rows
    )
    if inconsistent_units:
        warnings.append(
            ExtractionWarning(
                code=ExtractionWarningCode.INCONSISTENT_UNITS,
                message="The table contains conflicting currency or unit declarations.",
                page_number=page_number,
            )
        )

    table_id = uuid5(
        document_version_id,
        f"table:{page_number}:{table_number}:{source}",
    )
    parsed_rows: list[list[ExtractedCell]] = []
    for row in body_rows:
        parsed_row: list[ExtractedCell] = []
        for value in row:
            numeric_value, ambiguous = _parse_number(value)
            parsed_row.append(ExtractedCell(text=value, numeric_value=numeric_value))
            if ambiguous:
                warnings.append(
                    ExtractionWarning(
                        code=ExtractionWarningCode.AMBIGUOUS_VALUES,
                        message="A numeric cell uses separators without a declared locale.",
                        page_number=page_number,
                        table_id=table_id,
                    )
                )
        parsed_rows.append(parsed_row)

    return ExtractedTable(
        table_id=table_id,
        document_id=document_id,
        document_version_id=document_version_id,
        table_number=table_number,
        page_start=page_number,
        page_end=page_number,
        page_numbers=[page_number],
        title=title,
        column_headers=headers,
        row_labels=[row[0].text if row else "" for row in parsed_rows],
        rows=parsed_rows,
        units_by_column=units,
        currency_code=currency_code,
        currency_symbol=currency_symbol,
        footnotes=[],
        provenance=[
            TablePageProvenance(
                page_number=page_number,
                source=source,
                rows=normalized_rows,
                source_location=source_location,
            )
        ],
        warnings=warnings,
        quality_score=max(
            0.0,
            1.0
            - (0.35 if not has_header else 0.0)
            - (
                0.1
                if any(
                    warning.code is ExtractionWarningCode.AMBIGUOUS_VALUES for warning in warnings
                )
                else 0.0
            ),
        ),
        source=source,
    )


def _table_page_text(title: str, table: ExtractedTable) -> str:
    lines = [title, " | ".join(table.column_headers)]
    if table.currency_code:
        lines.append(f"Currency: {table.currency_code}")
    elif table.currency_symbol:
        lines.append(f"Currency: {table.currency_symbol}")
    if any(table.units_by_column):
        lines.append("Units: " + " | ".join(value or "" for value in table.units_by_column))
    lines.extend(" | ".join(cell.text for cell in row) for row in table.rows)
    return "\n".join(line for line in lines if line)


def _make_page(
    *,
    document_id: UUID,
    document_version_id: UUID,
    page_number: int,
    text: str,
    title: str,
    table_ids: list[UUID],
) -> ExtractedPage:
    return ExtractedPage(
        page_id=uuid5(document_version_id, f"page:{page_number}"),
        document_id=document_id,
        document_version_id=document_version_id,
        page_number=page_number,
        text=text,
        layout=[TextBlock(text=title, kind="heading", source="document")],
        headings=[title],
        section_path=[title] if title else [],
        table_ids=table_ids,
        is_scanned=False,
        extraction_quality=1.0 if text.strip() else 0.0,
        warnings=[]
        if text.strip()
        else [
            ExtractionWarning(
                code=ExtractionWarningCode.UNREADABLE_PAGE,
                message="No readable text was extracted from this source location.",
                page_number=page_number,
            )
        ],
    )


def _read_csv(content: bytes, *, settings: FinancialExtractionSettings) -> list[list[str]]:
    try:
        text = content.decode("utf-8-sig")
        sample = "\n".join(line for line in text.splitlines()[:50] if line.strip())
        delimiters: list[tuple[int, str]] = []
        for delimiter in (",", ";", "\t", "|"):
            try:
                sampled_rows = list(
                    csv.reader(
                        io.StringIO(sample, newline=""),
                        delimiter=delimiter,
                        strict=True,
                    )
                )
            except csv.Error:
                continue
            widths = {len(row) for row in sampled_rows if row}
            if len(widths) == 1 and widths and next(iter(widths)) > 1:
                delimiters.append((len(sampled_rows), delimiter))
        if not delimiters:
            raise ValueError("CSV does not have a consistent supported delimiter")
        delimiter = max(delimiters, key=lambda item: item[0])[1]
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        rows: list[list[str]] = []
        cell_count = 0
        for row_number, row in enumerate(reader, start=1):
            if row_number > settings.max_rows_per_sheet:
                raise ValueError("CSV row count exceeds the configured extraction limit")
            if len(row) > settings.max_columns:
                raise ValueError("CSV column count exceeds the configured extraction limit")
            cell_count += len(row)
            if cell_count > settings.max_cells:
                raise ValueError("CSV cell count exceeds the configured extraction limit")
            rows.append([value.strip() for value in row])
        return rows
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ValueError("The CSV is malformed or is not valid UTF-8") from exc


def _read_xlsx(
    content: bytes,
    *,
    settings: FinancialExtractionSettings,
) -> list[tuple[str, list[list[str]]]]:
    try:
        workbook = load_workbook(
            io.BytesIO(content),
            read_only=True,
            data_only=False,
            keep_links=False,
        )
    except (InvalidFileException, OSError, ValueError, zipfile.BadZipFile) as exc:
        raise ValueError("The XLSX workbook is corrupt or password-protected") from exc

    result: list[tuple[str, list[list[str]]]] = []
    total_cells = 0
    try:
        if len(workbook.worksheets) > settings.max_sheets:
            raise ValueError("Workbook sheet count exceeds the configured extraction limit")
        for worksheet in workbook.worksheets:
            if (worksheet.max_row or 0) > settings.max_rows_per_sheet:
                raise ValueError("Worksheet row count exceeds the configured extraction limit")
            if (worksheet.max_column or 0) > settings.max_columns:
                raise ValueError("Worksheet column count exceeds the configured extraction limit")
            rows: list[list[str]] = []
            for row in worksheet.iter_rows(values_only=True):
                if len(rows) >= settings.max_rows_per_sheet:
                    raise ValueError("Worksheet row count exceeds the configured extraction limit")
                values = [_cell_text(value) for value in row]
                total_cells += len(values)
                if total_cells > settings.max_cells:
                    raise ValueError("Workbook cell count exceeds the configured extraction limit")
                rows.append(values)
            if any(any(value.strip() for value in row) for row in rows):
                result.append((worksheet.title, rows))
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError("The XLSX workbook could not be decoded") from exc
    finally:
        workbook.close()
    if not result:
        raise ValueError("The XLSX workbook contains no populated worksheets")
    return result


def extract_tabular_document(
    content: bytes,
    *,
    document_id: UUID,
    document_version_id: UUID,
    filename: str,
    document_format: DocumentFormat,
    settings: FinancialExtractionSettings | None = None,
) -> DocumentExtraction:
    """Extract CSV/XLSX rows without evaluating formulas or scaling values."""
    if not content:
        raise ValueError("Financial dataset cannot be empty")
    extraction_settings = settings or FinancialExtractionSettings()
    if document_format is DocumentFormat.CSV:
        if len(content) > MAX_TEXT_DOCUMENT_BYTES:
            raise ValueError("CSV exceeds the configured extraction limit")
        sources = [(PurePath(filename).name, _read_csv(content, settings=extraction_settings))]
        parser_name = "csv"
    elif document_format is DocumentFormat.XLSX:
        sources = _read_xlsx(content, settings=extraction_settings)
        parser_name = "openpyxl"
    else:
        raise ValueError("Tabular extraction only supports CSV and XLSX")

    pages: list[ExtractedPage] = []
    tables: list[ExtractedTable] = []
    for page_number, (sheet_name, raw_rows) in enumerate(sources, start=1):
        title = f"Sheet: {sheet_name}" if document_format is DocumentFormat.XLSX else filename
        table = _rows_to_table(
            raw_rows,
            document_id=document_id,
            document_version_id=document_version_id,
            page_number=page_number,
            table_number=len(tables) + 1,
            title=title,
            source=parser_name,
            source_location={
                "sheet_name": sheet_name if document_format is DocumentFormat.XLSX else None,
                "row_start": 1,
                "row_end": len(raw_rows),
            },
        )
        tables.append(table)
        page_text = _table_page_text(title, table)
        pages.append(
            _make_page(
                document_id=document_id,
                document_version_id=document_version_id,
                page_number=page_number,
                text=page_text,
                title=title,
                table_ids=[table.table_id],
            )
        )

    return DocumentExtraction(
        document_id=document_id,
        document_version_id=document_version_id,
        parser_name=parser_name,
        page_count=len(pages),
        pages=pages,
        tables=tables,
        warnings=[],
    )


def _docx_text_and_tables(content: bytes) -> tuple[list[str], list[list[list[str]]]]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_DOCX_XML_BYTES:
                raise ValueError("DOCX document XML exceeds the configured extraction limit")
            root = ElementTree.fromstring(archive.read(info))
    except (KeyError, OSError, ValueError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise ValueError("The DOCX document is corrupt or password-protected") from exc

    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    body = root.find(f"{namespace}body")
    if body is None:
        raise ValueError("The DOCX document body is missing")

    paragraphs: list[str] = []
    tables: list[list[list[str]]] = []
    for child in body:
        if child.tag == f"{namespace}p":
            text = "".join(node.text or "" for node in child.iter(f"{namespace}t")).strip()
            if text:
                paragraphs.append(text)
        elif child.tag == f"{namespace}tbl":
            rows: list[list[str]] = []
            for row in child.findall(f"{namespace}tr"):
                rows.append(
                    [
                        " ".join(
                            text_node.text or "" for text_node in cell.iter(f"{namespace}t")
                        ).strip()
                        for cell in row.findall(f"{namespace}tc")
                    ]
                )
            if rows:
                tables.append(rows)
    return paragraphs, tables


def extract_document(
    content: bytes,
    *,
    document_id: UUID,
    document_version_id: UUID,
    filename: str,
    document_format: DocumentFormat,
    ocr_backend: OCRBackend | None = None,
    docling_analyzer: DoclingLayoutAnalyzer | None = None,
    pdf_settings: PDFExtractionSettings | None = None,
    financial_settings: FinancialExtractionSettings | None = None,
) -> DocumentExtraction:
    """Dispatch a validated document to a bounded format-specific extractor."""
    if document_format is DocumentFormat.PDF:
        extraction = extract_pdf(
            content,
            document_id=document_id,
            document_version_id=document_version_id,
            filename=filename,
            ocr_backend=ocr_backend,
            docling_analyzer=docling_analyzer,
            settings=pdf_settings,
        )
    elif document_format in {DocumentFormat.CSV, DocumentFormat.XLSX}:
        extraction = extract_tabular_document(
            content,
            document_id=document_id,
            document_version_id=document_version_id,
            filename=filename,
            document_format=document_format,
            settings=financial_settings,
        )
    elif document_format in {
        DocumentFormat.TXT,
        DocumentFormat.MARKDOWN,
        DocumentFormat.DOCX,
    }:
        if len(content) > MAX_TEXT_DOCUMENT_BYTES:
            raise ValueError("Text document exceeds the configured extraction limit")
        if document_format is DocumentFormat.DOCX:
            paragraphs, raw_tables = _docx_text_and_tables(content)
            page_parts = ["\n".join(paragraphs)]
        else:
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ValueError("Text document is not valid UTF-8") from exc
            page_parts = [part.strip() for part in text.split("\f") if part.strip()]
            paragraphs = page_parts
            raw_tables = []
        page_text = "\n".join(paragraphs)
        pages = [
            _make_page(
                document_id=document_id,
                document_version_id=document_version_id,
                page_number=index,
                text=part,
                title=filename,
                table_ids=[],
            )
            for index, part in enumerate(page_parts or [""], start=1)
        ]
        tables: list[ExtractedTable] = []
        for table_number, raw_rows in enumerate(raw_tables, start=1):
            tables.append(
                _rows_to_table(
                    raw_rows,
                    document_id=document_id,
                    document_version_id=document_version_id,
                    page_number=1,
                    table_number=table_number,
                    title=f"Table {table_number}",
                    source="docx",
                    source_location={"table_ordinal": table_number},
                )
            )
        if tables and pages:
            pages[0].table_ids.extend(table.table_id for table in tables)
            pages[0].text = "\n".join(
                [page_text, *(_table_page_text(table.title or "", table) for table in tables)]
            ).strip()
        if not any(page.text.strip() for page in pages):
            raise ValueError("The document contains no readable text or tables")
        extraction = DocumentExtraction(
            document_id=document_id,
            document_version_id=document_version_id,
            parser_name="docx-xml" if document_format is DocumentFormat.DOCX else "utf-8-text",
            page_count=len(pages),
            pages=pages,
            tables=tables,
            warnings=[],
        )
    else:
        raise ValueError("Unsupported document format")

    return extraction.model_copy(
        update={
            "document_metadata": extract_financial_metadata(filename, document_format, extraction)
        }
    )


def extract_financial_metadata(
    filename: str,
    document_format: DocumentFormat,
    extraction: DocumentExtraction,
) -> dict[str, object]:
    """Return only explicit, traceable classification and financial-period observations."""
    text = "\n".join(page.text for page in extraction.pages)[:100_000]
    searchable = f"{filename}\n{text}".casefold()
    candidates: list[dict[str, object]] = []
    for label, phrases in _CLASSIFICATION_RULES:
        hits = [phrase for phrase in phrases if phrase in searchable]
        if hits:
            candidates.append({"type": label, "matched_phrases": hits})
    if not candidates and document_format in {DocumentFormat.CSV, DocumentFormat.XLSX}:
        candidates.append(
            {
                "type": "financial_dataset",
                "matched_phrases": [document_format.value],
            }
        )

    def match_count(candidate: dict[str, object]) -> int:
        phrases = candidate.get("matched_phrases")
        return len(phrases) if isinstance(phrases, list) else 0

    candidates.sort(key=lambda item: (-match_count(item), str(item.get("type", ""))))
    fiscal_periods = sorted(
        {
            re.sub(r"\s+", "", match.group(1)).upper()
            for match in _FISCAL_PERIOD.finditer(searchable)
        }
    )
    quarters = sorted(
        {match.group(0).upper().replace(" ", "") for match in _QUARTER.finditer(searchable)}
    )
    accounting_basis = [
        term
        for term in ("consolidated", "standalone", "stand-alone")
        if re.search(rf"\b{re.escape(term)}\b", searchable)
    ]
    audit_status = [
        term for term in ("audited", "unaudited") if re.search(rf"\b{term}\b", searchable)
    ]
    currency_codes = sorted(
        {table.currency_code for table in extraction.tables if table.currency_code is not None}
    )
    units = sorted(
        {unit for table in extraction.tables for unit in table.units_by_column if unit is not None}
    )
    best_count = match_count(candidates[0]) if candidates else 0
    best_candidates = [
        candidate for candidate in candidates if match_count(candidate) == best_count
    ]
    classification = (
        str(best_candidates[0]["type"]) if best_count and len(best_candidates) == 1 else None
    )
    return {
        "format": document_format.value,
        "classification": {
            "value": classification,
            "status": "classified"
            if classification
            else ("ambiguous" if candidates else "unclassified"),
            "candidates": candidates,
            "method": "deterministic_keyword_rules",
        },
        "fiscal_periods_observed": fiscal_periods,
        "quarters_observed": quarters,
        "accounting_basis_observed": accounting_basis,
        "audit_status_observed": audit_status,
        "currency_codes_observed": currency_codes,
        "units_observed": units,
        "page_count": extraction.page_count,
        "table_count": len(extraction.tables),
        "parser_name": extraction.parser_name,
    }
