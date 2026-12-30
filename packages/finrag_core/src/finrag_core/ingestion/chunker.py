"""Stable, provenance-preserving chunks from persisted extraction output."""

import hashlib
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field

from finrag_core.retrieval.bm25 import tokenize

INDEXING_VERSION = "1"
CHUNK_ID_NAMESPACE = UUID("2f2a0a9c-9e45-4dd1-9af7-10a41db30fbe")


class ChunkPage(BaseModel):
    page_id: UUID
    page_number: int = Field(ge=1)
    text: str
    extraction_metadata: dict[str, object] = Field(default_factory=dict)


class ChunkTable(BaseModel):
    table_id: UUID
    table_number: int = Field(ge=1)
    caption: str | None = None
    cells: list[list[object]]
    extraction_metadata: dict[str, object] = Field(default_factory=dict)


class ChunkingDocument(BaseModel):
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    pages: list[ChunkPage]
    tables: list[ChunkTable]


class IndexedChunk(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk_id: UUID
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_id: UUID | None
    page_number: int = Field(ge=1)
    source_table_id: UUID | None
    section: str | None
    source_type: str
    text: str = Field(min_length=1)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    chunk_index: int = Field(ge=0)
    token_count: int = Field(ge=0)
    extraction_metadata: dict[str, object]
    indexing_version: str = INDEXING_VERSION


class StructureAwareChunker:
    def __init__(self, *, max_words: int = 300, overlap_words: int = 40) -> None:
        if max_words < 1:
            raise ValueError("max_words must be positive")
        if not 0 <= overlap_words < max_words:
            raise ValueError("overlap_words must be non-negative and smaller than max_words")
        self.max_words = max_words
        self.overlap_words = overlap_words

    def chunk(self, document: ChunkingDocument) -> list[IndexedChunk]:
        page_ids = {page.page_number: page.page_id for page in document.pages}
        candidates: list[tuple[int, int, str, UUID | None, str | None, str, dict[str, object]]] = []

        for page in sorted(document.pages, key=lambda item: item.page_number):
            section = self._section(page.extraction_metadata)
            for ordinal, text in enumerate(self._split_text(page.text)):
                metadata = {
                    "headings": page.extraction_metadata.get("headings", []),
                    "section_path": page.extraction_metadata.get("section_path", []),
                    "is_scanned": page.extraction_metadata.get("is_scanned", False),
                    "ocr_confidence": page.extraction_metadata.get("ocr_confidence"),
                    "extraction_quality": page.extraction_metadata.get("extraction_quality"),
                    "warnings": page.extraction_metadata.get("warnings", []),
                    "source_ordinal": ordinal,
                }
                candidates.append(
                    (page.page_number, 0, "page_text", page.page_id, section, text, metadata)
                )

        for table in sorted(document.tables, key=lambda item: item.table_number):
            candidates.extend(self._table_chunks(table, page_ids))

        chunks: list[IndexedChunk] = []
        for chunk_index, (
            page_number,
            _,
            source_type,
            page_id,
            section,
            text,
            extraction_metadata,
        ) in enumerate(sorted(candidates, key=lambda item: (item[0], item[1], str(item[3] or "")))):
            content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            source_table_id = (
                UUID(str(extraction_metadata["table_id"])) if source_type == "table" else None
            )
            ordinal_value = extraction_metadata.get("source_ordinal")
            ordinal = ordinal_value if isinstance(ordinal_value, int) else 0
            stable_name = (
                f"{document.document_version_id}:{source_type}:{page_number}:"
                f"{source_table_id or ''}:{ordinal}:{content_hash}"
            )
            chunks.append(
                IndexedChunk(
                    chunk_id=uuid5(CHUNK_ID_NAMESPACE, stable_name),
                    workspace_id=document.workspace_id,
                    document_id=document.document_id,
                    document_version_id=document.document_version_id,
                    page_id=page_id,
                    page_number=page_number,
                    source_table_id=source_table_id,
                    section=section,
                    source_type=source_type,
                    text=text,
                    content_hash=content_hash,
                    chunk_index=chunk_index,
                    token_count=len(tokenize(text)),
                    extraction_metadata=extraction_metadata,
                )
            )
        return chunks

    def _split_text(self, text: str) -> list[str]:
        words = text.split()
        if not words:
            return []
        chunks: list[str] = []
        start = 0
        while start < len(words):
            end = min(start + self.max_words, len(words))
            chunks.append(" ".join(words[start:end]))
            if end == len(words):
                break
            start = end - self.overlap_words
        return chunks

    @staticmethod
    def _section(metadata: dict[str, object]) -> str | None:
        path = metadata.get("section_path")
        if isinstance(path, list):
            sections = [str(item).strip() for item in path if str(item).strip()]
            if sections:
                return " > ".join(sections)
        headings = metadata.get("headings")
        if isinstance(headings, list):
            sections = [str(item).strip() for item in headings if str(item).strip()]
            if sections:
                return " > ".join(sections)
        return None

    def _table_chunks(
        self,
        table: ChunkTable,
        page_ids: dict[int, UUID],
    ) -> list[tuple[int, int, str, UUID | None, str | None, str, dict[str, object]]]:
        metadata = table.extraction_metadata
        headers = self._string_list(metadata.get("column_headers"))
        if not headers and table.cells:
            headers = [str(value) for value in table.cells[0]]
        if not headers:
            return []

        title = table.caption or str(metadata.get("title") or f"Table {table.table_number}")
        units = self._string_list(metadata.get("units_by_column"), preserve_none=True)
        currency = metadata.get("currency_code") or metadata.get("currency_symbol")
        footnotes = self._string_list(metadata.get("footnotes"))
        table_pages = self._table_page_rows(table, headers)
        if not table_pages:
            page_start_value = metadata.get("page_start", 1)
            page_start = page_start_value if isinstance(page_start_value, int) else 1
            table_pages = [(page_start, [list(map(str, row)) for row in table.cells[1:]])]

        candidates = []
        for page_number, rows in table_pages:
            page_start_value = metadata.get("page_start", 1)
            page_start = page_start_value if isinstance(page_start_value, int) else 1
            page_id = page_ids.get(page_number, page_ids.get(page_start))
            section = str(title) if title else None
            page_provenance = self._page_provenance(metadata, page_number)
            header_text = " | ".join(headers)
            if units:
                header_text += "\nUnits: " + " | ".join(units)
            if currency:
                header_text += f"\nCurrency: {currency}"
            row_texts: list[tuple[int, str]] = []
            for row_index, row in enumerate(rows):
                values = [str(value) for value in row]
                if not any(value.strip() for value in values):
                    continue
                label = values[0] if values else ""
                row_values = " | ".join(values[1:])
                row_texts.append((row_index, f"{label}: {row_values}" if row_values else label))

            pending: list[tuple[int, str]] = []
            ordinal = 0
            footnote_text = "Footnotes: " + " ".join(footnotes) if footnotes else ""
            fixed_words = len(title.split()) + len(header_text.split()) + len(footnote_text.split())

            def emit(
                rows_to_emit: list[tuple[int, str]],
                *,
                current_page_number: int = page_number,
                current_page_id: UUID | None = page_id,
                current_section: str | None = section,
                current_header_text: str = header_text,
                current_page_provenance: dict[str, object] = page_provenance,
            ) -> None:
                nonlocal ordinal
                if rows_to_emit:
                    candidates.append(
                        self._make_table_chunk(
                            table,
                            current_page_number,
                            current_page_id,
                            current_section,
                            title,
                            headers,
                            units,
                            currency,
                            footnotes,
                            rows_to_emit,
                            current_header_text,
                            ordinal,
                            current_page_provenance,
                        )
                    )
                    ordinal += 1

            pending_words = fixed_words
            for row_index, row_text in row_texts:
                row_words = len(row_text.split())
                if row_words + fixed_words + 4 > self.max_words:
                    emit(pending)
                    pending = []
                    row_tokens = row_text.split()
                    words_per_part = max(1, self.max_words - fixed_words - 4)
                    for part_number, start in enumerate(
                        range(0, len(row_tokens), words_per_part),
                        start=1,
                    ):
                        part_text = " ".join(row_tokens[start : start + words_per_part])
                        emit([(row_index, f"Row {row_index + 1} part {part_number}: {part_text}")])
                    pending_words = fixed_words
                    continue
                if pending and pending_words + row_words > self.max_words:
                    emit(pending)
                    pending = []
                    pending_words = fixed_words
                pending.append((row_index, row_text))
                pending_words += row_words
            emit(pending)
        return candidates

    @staticmethod
    def _table_page_rows(
        table: ChunkTable,
        headers: list[str],
    ) -> list[tuple[int, list[list[str]]]]:
        provenance = table.extraction_metadata.get("provenance")
        if not isinstance(provenance, list):
            return []
        page_rows: list[tuple[int, list[list[str]]]] = []
        for item in provenance:
            if not isinstance(item, dict):
                continue
            page_number = item.get("page_number")
            rows = item.get("rows")
            if not isinstance(page_number, int) or not isinstance(rows, list):
                continue
            normalized = [[str(value) for value in row] for row in rows if isinstance(row, list)]
            if normalized and (item.get("repeated_header") or normalized[0] == headers):
                normalized = normalized[1:]
            if normalized:
                page_rows.append((page_number, normalized))
        return page_rows

    @staticmethod
    def _string_list(value: object, *, preserve_none: bool = False) -> list[str]:
        if not isinstance(value, list):
            return []
        return [
            "" if item is None else str(item) for item in value if item is not None or preserve_none
        ]

    @staticmethod
    def _page_provenance(metadata: dict[str, object], page_number: int) -> dict[str, object]:
        provenance = metadata.get("provenance")
        if isinstance(provenance, list):
            for item in provenance:
                if isinstance(item, dict) and item.get("page_number") == page_number:
                    return item
        return {}

    @staticmethod
    def _make_table_chunk(
        table: ChunkTable,
        page_number: int,
        page_id: UUID | None,
        section: str | None,
        title: str,
        headers: list[str],
        units: list[str],
        currency: object,
        footnotes: list[str],
        rows: list[tuple[int, str]],
        header_text: str,
        ordinal: int,
        page_provenance: dict[str, object],
    ) -> tuple[int, int, str, UUID | None, str | None, str, dict[str, object]]:
        text = f"{title}\n{header_text}\n" + "\n".join(row for _, row in rows)
        if footnotes:
            text += "\nFootnotes: " + " ".join(footnotes)
        return (
            page_number,
            1,
            "table",
            page_id,
            section,
            text,
            {
                "table_id": str(table.table_id),
                "table_number": table.table_number,
                "title": title,
                "page_start": table.extraction_metadata.get("page_start"),
                "page_end": table.extraction_metadata.get("page_end"),
                "column_headers": headers,
                "row_labels": table.extraction_metadata.get("row_labels", []),
                "units_by_column": units,
                "currency": currency,
                "footnotes": footnotes,
                "page_number": page_number,
                "page_provenance": page_provenance,
                "numeric_values": table.extraction_metadata.get("numeric_values", []),
                "row_indices": [row_index for row_index, _ in rows],
                "source_ordinal": ordinal,
                "quality_score": table.extraction_metadata.get("quality_score"),
                "validation_status": table.extraction_metadata.get("validation_status"),
                "warnings": table.extraction_metadata.get("warnings", []),
            },
        )
