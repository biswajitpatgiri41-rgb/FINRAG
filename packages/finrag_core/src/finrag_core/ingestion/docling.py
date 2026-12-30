"""Optional Docling layout enrichment; imports remain lazy for lightweight workers."""

import io
from importlib import import_module
from typing import Any, Protocol

from .pdf import DoclingHeading, DoclingHints, DoclingTable, _currency_and_units


class _ConversionResult(Protocol):
    document: Any


class _DocumentConverter(Protocol):
    def convert(self, source: object) -> _ConversionResult: ...


class DoclingUnavailableError(RuntimeError):
    """Raised when Docling enrichment was requested but is not installed."""


class DoclingAnalyzer:
    def __init__(self, converter: _DocumentConverter | None = None) -> None:
        self._converter = converter

    def analyze(self, content: bytes, filename: str) -> DoclingHints:
        try:
            base_models = import_module("docling.datamodel.base_models")
            document_stream_type = base_models.DocumentStream
            if self._converter is None:
                converter_type = import_module("docling.document_converter").DocumentConverter
                converter = converter_type()
            else:
                converter = self._converter
        except (ImportError, AttributeError) as exc:
            raise DoclingUnavailableError(
                "Install the FINRAG documents extra to enable Docling enrichment"
            ) from exc
        source = document_stream_type(name=filename, stream=io.BytesIO(content))

        result = converter.convert(source)
        document = result.document
        headings: list[DoclingHeading] = []
        tables: list[DoclingTable] = []

        for item in document.texts:
            label = str(getattr(item.label, "value", item.label)).casefold()
            if label not in {"title", "section_header"}:
                continue
            for provenance in item.prov:
                page_number = int(provenance.page_no)
                if page_number < 1:
                    continue
                headings.append(
                    DoclingHeading(
                        page_number=page_number,
                        text=item.text,
                        level=int(getattr(item, "level", 1)),
                    )
                )
                break

        for table in document.tables:
            if not table.prov:
                continue
            page_number = int(table.prov[0].page_no)
            if page_number < 1:
                continue
            grid = table.data.grid
            header_row_count = table.data._count_column_header_rows(grid=grid)
            inferred_headers = header_row_count == 0 and bool(grid)
            if inferred_headers:
                header_row_count = 1
            header_rows = grid[:header_row_count]
            headers = [
                " ".join(
                    cell.text.strip()
                    for cell in (header_row[column_index] for header_row in header_rows)
                    if cell.text.strip()
                )
                for column_index in range(table.data.num_cols)
            ]
            rows = [[cell.text.strip() for cell in row] for row in grid[header_row_count:]]
            title = table.caption_text(document).strip() or None
            currency_code, currency_symbol, units, inconsistent_units = _currency_and_units(
                " ".join([title or "", *headers]),
                headers,
                rows,
            )
            bbox = None
            docling_page = document.pages.get(page_number)
            if table.prov and docling_page is not None and docling_page.size is not None:
                coordinates = table.prov[0].bbox.to_top_left_origin(
                    page_height=docling_page.size.height
                )
                parts = coordinates.as_tuple()
                if len(parts) == 4:
                    bbox = (
                        float(parts[0]),
                        float(parts[1]),
                        float(parts[2]),
                        float(parts[3]),
                    )
            tables.append(
                DoclingTable(
                    page_number=page_number,
                    rows=rows,
                    column_headers=headers,
                    title=title,
                    bbox=bbox,
                    currency_code=currency_code,
                    currency_symbol=currency_symbol,
                    units_by_column=units,
                    missing_headers=inferred_headers,
                    inconsistent_units=inconsistent_units,
                )
            )
        return DoclingHints(headings=headings, tables=tables)
