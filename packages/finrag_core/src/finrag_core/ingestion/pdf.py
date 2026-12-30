"""Deterministic PDF text, layout, table, and optional OCR extraction."""

import math
import re
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Protocol
from uuid import UUID, uuid5

import pymupdf

from .ocr import OCRBackend, OCRProcessingError, OCRUnavailableError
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

_CURRENCY_CODES = (
    "USD",
    "EUR",
    "GBP",
    "JPY",
    "CAD",
    "AUD",
    "CHF",
    "CNY",
    "INR",
    "KRW",
    "HKD",
    "BRL",
    "MXN",
    "SGD",
)
_CURRENCY_SYMBOLS = ("$", "€", "£", "¥", "₹")
_UNIT_PATTERNS = (
    (re.compile(r"\b(?:billions?|bn)\b", re.IGNORECASE), "billions"),
    (re.compile(r"\b(?:millions?|mm|mn)\b", re.IGNORECASE), "millions"),
    (re.compile(r"\b(?:thousands?|000s?)\b", re.IGNORECASE), "thousands"),
    (re.compile(r"\bper share\b", re.IGNORECASE), "per_share"),
    (re.compile(r"\bshares?\b", re.IGNORECASE), "shares"),
    (re.compile(r"\bpercent(?:age)?\b|%", re.IGNORECASE), "percent"),
)
_FOOTNOTE = re.compile(r"^\s*(?:(?:note|notes)\s*:|(?:\d{1,2}|[*†‡])[.)]?\s+)", re.IGNORECASE)
_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


class DoclingLayoutAnalyzer(Protocol):
    def analyze(self, content: bytes, filename: str) -> "DoclingHints": ...


class _PyMuPDFTableHeader(Protocol):
    names: list[str]
    external: bool


class _PyMuPDFTable(Protocol):
    header: _PyMuPDFTableHeader | None
    bbox: tuple[float, float, float, float]

    def extract(self) -> list[list[str | None]] | None: ...


@dataclass(frozen=True)
class DoclingHeading:
    page_number: int
    text: str
    level: int


@dataclass(frozen=True)
class DoclingTable:
    page_number: int
    rows: list[list[str]]
    column_headers: list[str]
    title: str | None = None
    bbox: tuple[float, float, float, float] | None = None
    currency_code: str | None = None
    currency_symbol: str | None = None
    units_by_column: list[str | None] = field(default_factory=list)
    missing_headers: bool = False
    inconsistent_units: bool = False


@dataclass(frozen=True)
class DoclingHints:
    headings: list[DoclingHeading] = field(default_factory=list)
    tables: list[DoclingTable] = field(default_factory=list)


@dataclass(frozen=True)
class PDFExtractionSettings:
    max_pages: int = 500
    min_scanned_text_chars: int = 80
    min_scanned_image_coverage: float = 0.25
    ocr_dpi: int = 200
    max_ocr_pixels: int = 20_000_000
    min_ocr_confidence: float = 0.65

    def __post_init__(self) -> None:
        if self.max_pages < 1:
            raise ValueError("max_pages must be positive")
        if self.min_scanned_text_chars < 0:
            raise ValueError("min_scanned_text_chars cannot be negative")
        if not 0 < self.min_scanned_image_coverage <= 1:
            raise ValueError("min_scanned_image_coverage must be between 0 and 1")
        if self.ocr_dpi < 72 or self.max_ocr_pixels < 1:
            raise ValueError("OCR render limits are invalid")
        if not 0 <= self.min_ocr_confidence <= 1:
            raise ValueError("min_ocr_confidence must be between 0 and 1")


@dataclass
class _TableCandidate:
    page_number: int
    local_number: int
    bbox: tuple[float, float, float, float] | None
    page_height: float
    title: str | None
    headers: list[str]
    rows: list[list[str]]
    footnotes: list[str]
    units_by_column: list[str | None]
    currency_code: str | None
    currency_symbol: str | None
    warnings: list[ExtractionWarning]
    provenance: TablePageProvenance
    source: str = "pymupdf"
    continuation_provenance: list[TablePageProvenance] = field(default_factory=list)


def _cell_text(cell: object) -> str:
    if cell is None:
        return ""
    return re.sub(r"\s+", " ", str(cell)).strip()


def _normalize_header(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _as_bbox(value: Sequence[float] | None) -> tuple[float, float, float, float] | None:
    if value is None or len(value) != 4:
        return None
    return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))


def _parse_number(value: str) -> tuple[Decimal | None, bool]:
    text = value.strip().replace("\u2212", "-").replace("\u00a0", "")
    if not text or text in {"-", "—", "–", "n/a", "na", "nil"}:
        return None, False

    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    text = text.rstrip("%").strip()
    text = re.sub(r"^[\$€£¥₹]\s*", "", text)
    text = re.sub(r"\s+", "", text)
    ambiguous = False

    if "," in text and "." in text:
        decimal_separator = "." if text.rfind(".") > text.rfind(",") else ","
        grouping_separator = "," if decimal_separator == "." else "."
        integer_part, fractional_part = text.rsplit(decimal_separator, 1)
        groups = integer_part.lstrip("+-").split(grouping_separator)
        if len(groups) > 1 and (
            not 1 <= len(groups[0]) <= 3 or any(len(group) != 3 for group in groups[1:])
        ):
            return None, True
        text = integer_part.replace(grouping_separator, "")
        text = f"{text}.{fractional_part}"
    elif "," in text:
        groups = text.lstrip("+-").split(",")
        if (
            len(groups) > 1
            and 1 <= len(groups[0]) <= 3
            and len(groups[-1]) == 3
            and all(len(group) == 3 for group in groups[1:])
        ):
            text = text.replace(",", "")
            ambiguous = True
        elif len(groups) == 2 and 1 <= len(groups[-1]) <= 2:
            text = text.replace(",", ".")
            ambiguous = True
        else:
            return None, True
    elif text.count(".") > 1:
        groups = text.lstrip("+-").split(".")
        if 1 <= len(groups[0]) <= 3 and all(len(group) == 3 for group in groups[1:]):
            text = text.replace(".", "")
            ambiguous = True
        else:
            return None, True

    if not _NUMBER.fullmatch(text):
        return None, False
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None, True
    return (-number if negative else number), ambiguous


def _currency_and_units(
    context: str, headers: list[str], rows: list[list[str]]
) -> tuple[str | None, str | None, list[str | None], bool]:
    upper = context.upper()
    currencies = [code for code in _CURRENCY_CODES if re.search(rf"\b{code}\b", upper)]
    currency_code = currencies[0] if len(currencies) == 1 else None
    symbols = [symbol for symbol in _CURRENCY_SYMBOLS if symbol in context]
    currency_symbol = symbols[0] if len(symbols) == 1 else None
    unit_matches = [unit for pattern, unit in _UNIT_PATTERNS if pattern.search(context)]
    inconsistent = len(currencies) > 1 or len(unit_matches) > 1
    unit = unit_matches[0] if len(unit_matches) == 1 else None
    units_by_column = [
        unit
        if any(_parse_number(row[column_index])[0] is not None for row in rows)
        or re.search(r"\b(?:19|20)\d{2}\b", header)
        else None
        for column_index, header in enumerate(headers)
    ]
    return currency_code, currency_symbol, units_by_column, inconsistent


def _layout_for_page(page: pymupdf.Page, page_number: int) -> list[TextBlock]:
    result: list[TextBlock] = []
    try:
        page_data = page.get_text("dict")
    except (RuntimeError, ValueError):
        return result
    spans: list[tuple[str, float, bool]] = []
    raw_blocks: list[tuple[str, tuple[float, float, float, float], float, bool]] = []
    for block in page_data.get("blocks", []):
        if block.get("type") != 0:
            continue
        block_spans = [
            span
            for line in block.get("lines", [])
            for span in line.get("spans", [])
            if str(span.get("text", "")).strip()
        ]
        text = _cell_text(" ".join(str(span.get("text", "")) for span in block_spans))
        if not text:
            continue
        size = max((float(span.get("size", 0)) for span in block_spans), default=0)
        bold = any(int(span.get("flags", 0)) & 16 for span in block_spans)
        bbox = _as_bbox(block.get("bbox", (0, 0, 0, 0))) or (0.0, 0.0, 0.0, 0.0)
        spans.extend(
            (
                str(span.get("text", "")),
                float(span.get("size", 0)),
                bool(int(span.get("flags", 0)) & 16),
            )
            for span in block_spans
        )
        raw_blocks.append((text, bbox, size, bold))

    typical_size = statistics.median(size for _, size, _ in spans if size > 0) if spans else 0
    for text, bbox, size, bold in raw_blocks:
        looks_heading = (
            len(text) <= 160
            and len(text.split()) <= 24
            and not re.fullmatch(r"[\d\s.,()%$€£¥₹+\-/]+", text)
            and (size >= typical_size * 1.35 or (bold and size >= typical_size * 1.12))
        )
        result.append(
            TextBlock(
                text=text,
                bbox=bbox,
                kind="heading" if looks_heading else "text",
                heading_level=1 if looks_heading else None,
                source="pymupdf",
            )
        )
    return result


def _image_coverage(page: pymupdf.Page) -> float:
    page_area = max(float(page.rect.width * page.rect.height), 1.0)
    coverage = 0.0
    try:
        images = page.get_image_info(xrefs=True)
    except (RuntimeError, ValueError):
        return 0.0
    for image in images:
        bbox = image.get("bbox")
        if not bbox:
            continue
        rect = pymupdf.Rect(bbox) & page.rect
        coverage += max(0.0, float(rect.width * rect.height))
    return min(coverage / page_area, 1.0)


def _render_for_ocr(page: pymupdf.Page, settings: PDFExtractionSettings) -> bytes:
    requested_scale = settings.ocr_dpi / 72
    requested_pixels = page.rect.width * page.rect.height * requested_scale**2
    scale = min(requested_scale, math.sqrt(settings.max_ocr_pixels / max(requested_pixels, 1)))
    if scale < 1:
        raise ValueError("Page dimensions exceed the OCR pixel limit at 72 DPI")
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale),
        colorspace=pymupdf.csGRAY,
        alpha=False,
        annots=False,
    )
    if pixmap.width * pixmap.height > settings.max_ocr_pixels:
        raise ValueError("Rendered OCR page exceeds the configured pixel limit")
    return pixmap.tobytes("png")


def _candidate_from_table(
    *,
    table: _PyMuPDFTable,
    page: pymupdf.Page,
    page_number: int,
    local_number: int,
    page_blocks: list[TextBlock],
) -> _TableCandidate:
    warning_list: list[ExtractionWarning] = []
    raw_rows = [[_cell_text(cell) for cell in row] for row in (table.extract() or [])]
    header_info = table.header
    header_names = [_cell_text(name) for name in (header_info.names if header_info else [])]
    external_header = bool(header_info and header_info.external)

    if external_header and header_names:
        headers = header_names
        body_rows = raw_rows
    elif raw_rows:
        headers = header_names or raw_rows[0]
        if not header_names:
            warning_list.append(
                ExtractionWarning(
                    code=ExtractionWarningCode.MISSING_HEADERS,
                    message="No header metadata was detected; the first row was inferred as headers.",
                    page_number=page_number,
                )
            )
        if header_names and [_normalize_header(cell) for cell in raw_rows[0]] != [
            _normalize_header(cell) for cell in header_names
        ]:
            body_rows = raw_rows
            warning_list.append(
                ExtractionWarning(
                    code=ExtractionWarningCode.BROKEN_TABLE_STRUCTURE,
                    message="Detected header metadata does not match the first table row.",
                    page_number=page_number,
                )
            )
        else:
            body_rows = raw_rows[1:]
    else:
        headers = header_names
        body_rows = []

    column_count = max([len(headers), *(len(row) for row in body_rows)], default=0)
    if column_count == 0:
        warning_list.append(
            ExtractionWarning(
                code=ExtractionWarningCode.BROKEN_TABLE_STRUCTURE,
                message="The PDF parser found a table without extractable cells.",
                page_number=page_number,
            )
        )
    if not headers or not any(headers):
        warning_list.append(
            ExtractionWarning(
                code=ExtractionWarningCode.MISSING_HEADERS,
                message="No reliable column headers were detected.",
                page_number=page_number,
            )
        )
    if len(headers) != column_count or any(len(row) != column_count for row in body_rows):
        warning_list.append(
            ExtractionWarning(
                code=ExtractionWarningCode.BROKEN_TABLE_STRUCTURE,
                message="Rows have different cell counts; missing cells are preserved as empty.",
                page_number=page_number,
            )
        )
    headers = (headers + [""] * column_count)[:column_count]
    body_rows = [(row + [""] * column_count)[:column_count] for row in body_rows]

    bbox = _as_bbox(table.bbox)
    bbox_top = bbox[1] if bbox is not None else None
    bbox_bottom = bbox[3] if bbox is not None else None
    caption_blocks: list[tuple[float, str]] = []
    for block in page_blocks:
        if bbox_top is None or block.bbox is None or len(block.text) > 180:
            continue
        if block.bbox[3] <= bbox_top and bbox_top - block.bbox[3] <= 90:
            caption_blocks.append((block.bbox[3], block.text))
    title = max(caption_blocks, key=lambda item: item[0])[1] if caption_blocks else None
    footnotes = [
        block.text
        for block in page_blocks
        if bbox_bottom is not None
        and block.bbox is not None
        and block.bbox[1] >= bbox_bottom
        and block.bbox[1] - bbox_bottom <= 120
        and _FOOTNOTE.search(block.text)
    ]
    context = " ".join([title or "", *headers, *footnotes])
    currency_code, currency_symbol, units, inconsistent_units = _currency_and_units(
        context, headers, body_rows
    )
    if inconsistent_units:
        warning_list.append(
            ExtractionWarning(
                code=ExtractionWarningCode.INCONSISTENT_UNITS,
                message="The table context contains conflicting currency or unit declarations.",
                page_number=page_number,
            )
        )
    return _TableCandidate(
        page_number=page_number,
        local_number=local_number,
        bbox=bbox,
        page_height=float(page.rect.height),
        title=title,
        headers=headers,
        rows=body_rows,
        footnotes=footnotes,
        units_by_column=units,
        currency_code=currency_code,
        currency_symbol=currency_symbol,
        warnings=warning_list,
        provenance=TablePageProvenance(
            page_number=page_number,
            bbox=bbox,
            source="pymupdf",
            rows=raw_rows,
        ),
    )


def _extract_candidates(
    page: pymupdf.Page, page_number: int, blocks: list[TextBlock]
) -> list[_TableCandidate]:
    try:
        tables = page.find_tables().tables
    except (RuntimeError, ValueError):
        return []
    candidates: list[_TableCandidate] = []
    for local_number, table in enumerate(tables, start=1):
        try:
            candidates.append(
                _candidate_from_table(
                    table=table,
                    page=page,
                    page_number=page_number,
                    local_number=local_number,
                    page_blocks=blocks,
                )
            )
        except (RuntimeError, ValueError, IndexError):
            candidates.append(
                _TableCandidate(
                    page_number=page_number,
                    local_number=local_number,
                    bbox=None,
                    page_height=float(page.rect.height),
                    title=None,
                    headers=[],
                    rows=[],
                    footnotes=[],
                    units_by_column=[],
                    currency_code=None,
                    currency_symbol=None,
                    warnings=[
                        ExtractionWarning(
                            code=ExtractionWarningCode.TABLE_EXTRACTION_FAILED,
                            message="A detected table could not be decoded reliably.",
                            page_number=page_number,
                        )
                    ],
                    provenance=TablePageProvenance(
                        page_number=page_number,
                        source="pymupdf",
                        rows=[],
                    ),
                )
            )
    return candidates


def _same_continuous_table(previous: _TableCandidate, current: _TableCandidate) -> bool:
    return bool(
        previous.page_number + 1 == current.page_number
        and previous.headers
        and [_normalize_header(value) for value in previous.headers]
        == [_normalize_header(value) for value in current.headers]
        and previous.bbox is not None
        and current.bbox is not None
        and previous.bbox[3] / previous.page_height >= 0.75
        and current.bbox[1] / current.page_height <= 0.25
    )


def _merge_table_candidates(candidates: list[_TableCandidate]) -> list[_TableCandidate]:
    merged: list[_TableCandidate] = []
    for candidate in sorted(candidates, key=lambda item: (item.page_number, item.local_number)):
        if merged and _same_continuous_table(merged[-1], candidate):
            previous = merged[-1]
            previous.rows.extend(candidate.rows)
            previous.footnotes.extend(
                note for note in candidate.footnotes if note not in previous.footnotes
            )
            previous.warnings.extend(candidate.warnings)
            if (
                (
                    previous.currency_code
                    and candidate.currency_code
                    and previous.currency_code != candidate.currency_code
                )
                or (
                    previous.currency_symbol
                    and candidate.currency_symbol
                    and previous.currency_symbol != candidate.currency_symbol
                )
                or (
                    any(previous.units_by_column)
                    and any(candidate.units_by_column)
                    and previous.units_by_column != candidate.units_by_column
                )
            ):
                previous.warnings.append(
                    ExtractionWarning(
                        code=ExtractionWarningCode.INCONSISTENT_UNITS,
                        message="Continued table pages declare different units or currencies.",
                        page_number=candidate.page_number,
                    )
                )
            candidate.provenance.repeated_header = True
            previous.continuation_provenance.append(candidate.provenance)
        else:
            merged.append(candidate)
    return merged


def _make_output_table(
    candidate: _TableCandidate,
    table_number: int,
    document_id: UUID,
    document_version_id: UUID,
) -> ExtractedTable:
    table_id = uuid5(document_version_id, f"table:{candidate.page_number}:{candidate.local_number}")
    table_warnings = [
        warning.model_copy(update={"table_id": table_id}) for warning in candidate.warnings
    ]
    rows: list[list[ExtractedCell]] = []
    for row in candidate.rows:
        extracted_row: list[ExtractedCell] = []
        for value in row:
            number, ambiguous = _parse_number(value)
            extracted_row.append(ExtractedCell(text=value, numeric_value=number))
            if ambiguous:
                table_warnings.append(
                    ExtractionWarning(
                        code=ExtractionWarningCode.AMBIGUOUS_VALUES,
                        message="A numeric cell uses separators without a declared locale.",
                        page_number=candidate.page_number,
                        table_id=table_id,
                    )
                )
        rows.append(extracted_row)
    valid_headers = [header for header in candidate.headers if header]
    quality = 1.0
    if not valid_headers:
        quality -= 0.35
    if any(
        warning.code is ExtractionWarningCode.BROKEN_TABLE_STRUCTURE for warning in table_warnings
    ):
        quality -= 0.35
    if any(warning.code is ExtractionWarningCode.AMBIGUOUS_VALUES for warning in table_warnings):
        quality -= 0.1
    provenance = [candidate.provenance, *candidate.continuation_provenance]
    page_numbers = [item.page_number for item in provenance]
    return ExtractedTable(
        table_id=table_id,
        document_id=document_id,
        document_version_id=document_version_id,
        table_number=table_number,
        page_start=min(page_numbers),
        page_end=max(page_numbers),
        page_numbers=page_numbers,
        title=candidate.title,
        column_headers=candidate.headers,
        row_labels=[row[0].text if row else "" for row in rows],
        rows=rows,
        units_by_column=candidate.units_by_column,
        currency_code=candidate.currency_code,
        currency_symbol=candidate.currency_symbol,
        footnotes=candidate.footnotes,
        provenance=provenance,
        warnings=table_warnings,
        quality_score=max(0.0, quality),
        source=candidate.source,
    )


def extract_pdf(
    content: bytes,
    *,
    document_id: UUID,
    document_version_id: UUID,
    filename: str = "document.pdf",
    ocr_backend: OCRBackend | None = None,
    docling_analyzer: DoclingLayoutAnalyzer | None = None,
    settings: PDFExtractionSettings | None = None,
) -> DocumentExtraction:
    """Extract a PDF from memory, retaining stable IDs and original page numbers."""
    extraction_settings = settings or PDFExtractionSettings()
    if not content:
        raise ValueError("PDF content cannot be empty")
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise ValueError("The uploaded content is not a readable PDF") from exc

    with document:
        if document.needs_pass:
            raise ValueError("Password-protected PDFs cannot be extracted")
        if document.page_count == 0:
            return DocumentExtraction(
                document_id=document_id,
                document_version_id=document_version_id,
                parser_name="pymupdf",
                page_count=0,
                pages=[],
                tables=[],
                warnings=[
                    ExtractionWarning(
                        code=ExtractionWarningCode.EMPTY_DOCUMENT,
                        message="The PDF contains no pages.",
                    )
                ],
            )
        if document.page_count > extraction_settings.max_pages:
            raise ValueError("PDF page count exceeds the configured extraction limit")

        docling_hints = (
            docling_analyzer.analyze(content, filename) if docling_analyzer else DoclingHints()
        )
        toc_by_page: dict[int, list[tuple[str, int]]] = {}
        try:
            for level, title, page_number in document.get_toc(simple=True):
                if 1 <= int(page_number) <= document.page_count:
                    toc_by_page.setdefault(int(page_number), []).append(
                        (str(title).strip(), int(level))
                    )
        except (RuntimeError, ValueError):
            toc_by_page = {}

        pages: list[ExtractedPage] = []
        candidates: list[_TableCandidate] = []
        all_warnings: list[ExtractionWarning] = []
        section_stack: list[str] = []
        for page_index in range(document.page_count):
            page_number = page_index + 1
            page: pymupdf.Page = document.load_page(page_index)
            page_warnings: list[ExtractionWarning] = []
            try:
                page_text = page.get_text("text", sort=True).strip()
            except (RuntimeError, ValueError):
                page_text = ""
            layout = _layout_for_page(page, page_number)
            toc_headings = toc_by_page.get(page_number, [])
            docling_headings = [
                (heading.text, heading.level)
                for heading in docling_hints.headings
                if heading.page_number == page_number
            ]
            headings = toc_headings or docling_headings
            if headings:
                layout = [block for block in layout if block.kind != "heading"] + [
                    TextBlock(
                        text=title,
                        kind="heading",
                        heading_level=level,
                        source="pymupdf_toc" if toc_headings else "docling",
                    )
                    for title, level in headings
                ]
            else:
                headings = [
                    (block.text, block.heading_level or 1)
                    for block in layout
                    if block.kind == "heading"
                ]
            headings_text = [title for title, _ in headings]
            for title, level in headings:
                depth = max(1, min(level, 12))
                while len(section_stack) < depth:
                    section_stack.append("")
                section_stack[depth - 1] = title
                del section_stack[depth:]

            image_coverage = _image_coverage(page)
            is_scanned = (
                len(page_text) < extraction_settings.min_scanned_text_chars
                and image_coverage >= extraction_settings.min_scanned_image_coverage
            )
            ocr_confidence: float | None = None
            if is_scanned:
                if ocr_backend is None:
                    page_warnings.append(
                        ExtractionWarning(
                            code=ExtractionWarningCode.OCR_UNAVAILABLE,
                            message="This page appears scanned, but no OCR backend is configured.",
                            page_number=page_number,
                        )
                    )
                else:
                    try:
                        image = _render_for_ocr(page, extraction_settings)
                        ocr_result = ocr_backend.recognize(image)
                        page_text = "\n".join(
                            part for part in (page_text, ocr_result.text.strip()) if part
                        )
                        ocr_confidence = ocr_result.confidence
                        if (
                            ocr_confidence is None
                            or ocr_confidence < extraction_settings.min_ocr_confidence
                        ):
                            page_warnings.append(
                                ExtractionWarning(
                                    code=ExtractionWarningCode.OCR_UNCERTAINTY,
                                    message="OCR confidence is low or unavailable; verify values against the source.",
                                    page_number=page_number,
                                )
                            )
                        if ocr_result.text.strip():
                            layout.append(
                                TextBlock(text=ocr_result.text.strip(), source="tesseract")
                            )
                    except OCRUnavailableError:
                        page_warnings.append(
                            ExtractionWarning(
                                code=ExtractionWarningCode.OCR_UNAVAILABLE,
                                message="This page appears scanned, but the configured OCR backend is unavailable.",
                                page_number=page_number,
                            )
                        )
                    except (OCRProcessingError, ValueError, RuntimeError):
                        page_warnings.append(
                            ExtractionWarning(
                                code=ExtractionWarningCode.OCR_UNCERTAINTY,
                                message="OCR could not read this page within configured limits.",
                                page_number=page_number,
                            )
                        )
            if not page_text.strip():
                page_warnings.append(
                    ExtractionWarning(
                        code=ExtractionWarningCode.UNREADABLE_PAGE,
                        message="No readable text was extracted from this page.",
                        page_number=page_number,
                    )
                )

            page_candidates = _extract_candidates(page, page_number, layout)
            for hint in docling_hints.tables:
                if hint.page_number != page_number or page_candidates:
                    continue
                headers = list(hint.column_headers)
                rows = [list(row) for row in hint.rows]
                if (
                    rows
                    and headers
                    and [_normalize_header(value) for value in rows[0]]
                    == [_normalize_header(value) for value in headers]
                ):
                    rows = rows[1:]
                column_count = max([len(headers), *(len(row) for row in rows)], default=0)
                headers = (headers + [""] * column_count)[:column_count]
                rows = [(row + [""] * column_count)[:column_count] for row in rows]
                docling_candidate = _TableCandidate(
                    page_number=page_number,
                    local_number=len(page_candidates) + 1,
                    bbox=hint.bbox,
                    page_height=float(page.rect.height),
                    title=hint.title,
                    headers=headers,
                    rows=rows,
                    footnotes=[],
                    units_by_column=(hint.units_by_column + [None] * column_count)[:column_count],
                    currency_code=hint.currency_code,
                    currency_symbol=hint.currency_symbol,
                    warnings=[
                        ExtractionWarning(
                            code=ExtractionWarningCode.MISSING_HEADERS,
                            message=(
                                "Docling did not mark header cells; the first row was inferred "
                                "as column headers."
                            ),
                            page_number=page_number,
                        )
                    ]
                    if hint.missing_headers
                    else [],
                    provenance=TablePageProvenance(
                        page_number=page_number,
                        bbox=hint.bbox,
                        source="docling",
                        rows=[headers, *rows],
                    ),
                    source="docling",
                )
                if hint.inconsistent_units:
                    docling_candidate.warnings.append(
                        ExtractionWarning(
                            code=ExtractionWarningCode.INCONSISTENT_UNITS,
                            message="The table context contains conflicting currency or unit declarations.",
                            page_number=page_number,
                        )
                    )
                page_candidates.append(docling_candidate)
            candidates.extend(page_candidates)
            all_warnings.extend(page_warnings)
            quality = 1.0 if page_text.strip() else 0.0
            if page_warnings:
                quality = max(0.0, quality - 0.2 * len(page_warnings))
            if ocr_confidence is not None:
                quality = min(quality, ocr_confidence)
            page_id = uuid5(document_version_id, f"page:{page_number}")
            pages.append(
                ExtractedPage(
                    page_id=page_id,
                    document_id=document_id,
                    document_version_id=document_version_id,
                    page_number=page_number,
                    text=page_text,
                    layout=layout,
                    headings=headings_text,
                    section_path=[section for section in section_stack if section],
                    table_ids=[],
                    is_scanned=is_scanned,
                    ocr_confidence=ocr_confidence,
                    extraction_quality=quality,
                    warnings=page_warnings,
                )
            )

        merged_candidates = _merge_table_candidates(candidates)
        tables = [
            _make_output_table(candidate, number, document_id, document_version_id)
            for number, candidate in enumerate(merged_candidates, start=1)
        ]
        page_lookup = {page.page_number: page for page in pages}
        for table in tables:
            for page_number in table.page_numbers:
                extracted_page = page_lookup.get(page_number)
                if extracted_page is not None:
                    extracted_page.table_ids.append(table.table_id)
        return DocumentExtraction(
            document_id=document_id,
            document_version_id=document_version_id,
            parser_name="pymupdf+docling" if docling_analyzer else "pymupdf",
            page_count=document.page_count,
            pages=pages,
            tables=tables,
            warnings=all_warnings,
        )
