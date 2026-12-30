import subprocess
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pymupdf
import pytest
from finrag_core.ingestion import (
    ExpectedTable,
    ExtractionWarningCode,
    OCRResult,
    PDFExtractionSettings,
    TesseractOCR,
    extract_pdf,
    table_cell_accuracy,
)
from finrag_core.ingestion.pdf import _candidate_from_table
from finrag_core.ingestion.schemas import TextBlock


def _draw_table(
    page: pymupdf.Page,
    *,
    top: float,
    rows: list[list[str]],
    row_height: float = 30,
) -> tuple[float, float]:
    x_positions = [60.0, 250.0, 390.0, 550.0]
    bottom = top + row_height * len(rows)
    for y in [top + row_height * index for index in range(len(rows) + 1)]:
        page.draw_line((x_positions[0], y), (x_positions[-1], y), width=0.8)
    for x in x_positions:
        page.draw_line((x, top), (x, bottom), width=0.8)
    for row_index, row in enumerate(rows):
        baseline = top + row_height * row_index + 20
        for column_index, value in enumerate(row):
            page.insert_text(
                (x_positions[column_index] + 8, baseline),
                value,
                fontsize=10,
            )
    return top, bottom


def _financial_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text(
        (60, 82),
        "Consolidated Financial Results (USD millions)",
        fontsize=14,
    )
    _draw_table(
        page,
        top=120,
        rows=[
            ["Metric", "2025", "2024"],
            ["Revenue", "1,234", "1,100"],
            ["Net income", "250", "220"],
        ],
    )
    page.insert_text((60, 250), "Note: Amounts in USD millions.", fontsize=9)
    content = document.tobytes()
    document.close()
    return content


def _scanned_pdf() -> bytes:
    source = pymupdf.open()
    source_page = source.new_page(width=500, height=700)
    source_page.insert_text((50, 100), "Scanned revenue 125.50", fontsize=24)
    raster = source_page.get_pixmap(matrix=pymupdf.Matrix(1, 1)).tobytes("png")
    scanned = pymupdf.open()
    scanned_page = scanned.new_page(width=500, height=700)
    scanned_page.insert_image(scanned_page.rect, stream=raster)
    content = scanned.tobytes()
    source.close()
    scanned.close()
    return content


def _two_page_pdf() -> bytes:
    document = pymupdf.open()
    document.new_page()
    document.new_page()
    content = document.tobytes()
    document.close()
    return content


def _continued_table_pdf() -> bytes:
    document = pymupdf.open()
    first_page = document.new_page(width=612, height=792)
    first_page.insert_text((60, 85), "Consolidated Results", fontsize=13)
    _draw_table(
        first_page,
        top=580,
        rows=[
            ["Metric", "2025", "2024"],
            ["Revenue", "100", "90"],
        ],
    )
    second_page = document.new_page(width=612, height=792)
    _draw_table(
        second_page,
        top=60,
        rows=[
            ["Metric", "2025", "2024"],
            ["Net income", "25", "20"],
        ],
    )
    content = document.tobytes()
    document.close()
    return content


def test_synthetic_pdf_preserves_financial_table_values_and_provenance() -> None:
    document_id = uuid4()
    version_id = uuid4()
    result = extract_pdf(
        _financial_pdf(),
        document_id=document_id,
        document_version_id=version_id,
    )

    assert result.page_count == 1
    assert len(result.pages) == 1
    assert len(result.tables) == 1
    table = result.tables[0]
    assert table.document_id == document_id
    assert table.document_version_id == version_id
    assert table.page_numbers == [1]
    assert table.column_headers == ["Metric", "2025", "2024"]
    assert table.row_labels == ["Revenue", "Net income"]
    assert table.rows[0][1].text == "1,234"
    assert table.rows[0][1].numeric_value == Decimal(1234)
    assert table.rows[0][2].numeric_value == Decimal(1100)
    assert table.currency_code == "USD"
    assert table.units_by_column == [None, "millions", "millions"]
    assert table.footnotes == ["Note: Amounts in USD millions."]
    assert result.pages[0].table_ids == [table.table_id]
    assert table.provenance[0].page_number == 1
    assert (
        table_cell_accuracy(
            table,
            ExpectedTable(
                column_headers=["Metric", "2025", "2024"],
                rows=[
                    ["Revenue", "1,234", "1,100"],
                    ["Net income", "250", "220"],
                ],
            ),
        ).accuracy
        == 1.0
    )
    assert any(warning.code is ExtractionWarningCode.AMBIGUOUS_VALUES for warning in table.warnings)


def test_table_accuracy_counts_missing_and_extra_cells() -> None:
    extraction = extract_pdf(
        _financial_pdf(),
        document_id=uuid4(),
        document_version_id=uuid4(),
    )
    table = extraction.tables[0].model_copy(update={"rows": extraction.tables[0].rows[:1]})

    accuracy = table_cell_accuracy(
        table,
        ExpectedTable(
            column_headers=["Metric", "2025", "2024"],
            rows=[
                ["Revenue", "1,234", "1,100"],
                ["Net income", "250", "220"],
            ],
        ),
    )
    assert accuracy.compared_cells == 9
    assert accuracy.matched_cells == 6
    assert accuracy.accuracy == pytest.approx(6 / 9)


def test_continued_table_keeps_each_page_and_only_merges_matching_headers() -> None:
    result = extract_pdf(
        _continued_table_pdf(),
        document_id=uuid4(),
        document_version_id=uuid4(),
    )

    assert len(result.tables) == 1
    table = result.tables[0]
    assert table.page_numbers == [1, 2]
    assert table.page_start == 1
    assert table.page_end == 2
    assert table.row_labels == ["Revenue", "Net income"]
    assert [item.repeated_header for item in table.provenance] == [False, True]
    assert result.pages[0].table_ids == [table.table_id]
    assert result.pages[1].table_ids == [table.table_id]


def test_table_quality_warnings_cover_missing_headers_structure_and_units() -> None:
    document = pymupdf.open()
    page = document.new_page()
    table = type(
        "TableStub",
        (),
        {
            "header": type("HeaderStub", (), {"names": [], "external": False})(),
            "bbox": (40.0, 100.0, 500.0, 200.0),
            "extract": lambda self: [
                ["Metric", "2025"],
                ["Revenue", "1,000", "unexpected"],
            ],
        },
    )()

    candidate = _candidate_from_table(
        table=table,
        page=page,
        page_number=1,
        local_number=1,
        page_blocks=[
            TextBlock(
                text="Results (USD millions and EUR thousands)",
                bbox=(40.0, 60.0, 400.0, 80.0),
            )
        ],
    )
    warning_codes = {warning.code for warning in candidate.warnings}
    document.close()

    assert {
        ExtractionWarningCode.MISSING_HEADERS,
        ExtractionWarningCode.BROKEN_TABLE_STRUCTURE,
        ExtractionWarningCode.INCONSISTENT_UNITS,
    }.issubset(warning_codes)


def test_scanned_page_uses_ocr_and_reports_low_confidence() -> None:
    class FakeOCR:
        def recognize(self, image: bytes) -> OCRResult:
            assert image.startswith(b"\x89PNG")
            return OCRResult(text="Scanned revenue 125.50", confidence=0.3)

    result = extract_pdf(
        _scanned_pdf(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        ocr_backend=FakeOCR(),
    )

    page = result.pages[0]
    assert page.is_scanned
    assert page.ocr_confidence == 0.3
    assert "125.50" in page.text
    assert any(warning.code is ExtractionWarningCode.OCR_UNCERTAINTY for warning in page.warnings)


def test_scanned_page_without_ocr_is_never_reported_as_verified() -> None:
    result = extract_pdf(
        _scanned_pdf(),
        document_id=uuid4(),
        document_version_id=uuid4(),
    )

    assert result.pages[0].is_scanned
    assert not result.pages[0].text
    assert {warning.code for warning in result.pages[0].warnings} == {
        ExtractionWarningCode.OCR_UNAVAILABLE,
        ExtractionWarningCode.UNREADABLE_PAGE,
    }


def test_ocr_adapter_parses_confidence_and_has_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        assert kwargs["timeout"] == 2
        return subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=b"level\tconf\ttext\n5\t90\tRevenue\n5\t80\t125.50\n",
            stderr=b"",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = TesseractOCR(
        executable=str(Path(__file__).resolve()),
        timeout_seconds=2,
    ).recognize(b"\x89PNG sample")

    assert result.text == "Revenue 125.50"
    assert result.confidence == pytest.approx(0.85)


def test_pdf_input_and_page_limits_are_enforced() -> None:
    with pytest.raises(ValueError, match="not a readable PDF"):
        extract_pdf(
            b"not a pdf",
            document_id=uuid4(),
            document_version_id=uuid4(),
        )
    with pytest.raises(ValueError, match="page count"):
        extract_pdf(
            _two_page_pdf(),
            document_id=uuid4(),
            document_version_id=uuid4(),
            settings=PDFExtractionSettings(max_pages=1),
        )
