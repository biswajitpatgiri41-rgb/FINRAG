from __future__ import annotations

from io import BytesIO
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from finrag_core.documents.validation import DocumentFormat
from finrag_core.ingestion.financial import (
    FinancialExtractionSettings,
    extract_document,
    extract_tabular_document,
)
from finrag_core.ingestion.schemas import ExtractionWarningCode
from openpyxl import Workbook


def _xlsx_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Consolidated FY2025"
    sheet.append(["Metric", "FY2025", "FY2024"])
    sheet.append(["Revenue (USD millions)", 1250, 1100])
    sheet.append(["Net income", 125, 100])
    sheet["B4"] = "=SUM(B2:B3)"
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def _docx_bytes() -> bytes:
    document_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:p><w:r><w:t>Quarter ended FY2025</w:t></w:r></w:p>
        <w:tbl>
          <w:tr>
            <w:tc><w:p><w:r><w:t>Metric</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>USD millions</w:t></w:r></w:p></w:tc>
          </w:tr>
          <w:tr>
            <w:tc><w:p><w:r><w:t>Revenue</w:t></w:r></w:p></w:tc>
            <w:tc><w:p><w:r><w:t>125</w:t></w:r></w:p></w:tc>
          </w:tr>
        </w:tbl>
      </w:body>
    </w:document>"""
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", document_xml)
    return output.getvalue()


def test_csv_extraction_preserves_numeric_text_currency_units_and_period() -> None:
    result = extract_document(
        (b'Metric,2025,2024\nRevenue (INR millions),"1,250","1,100"\n'),
        document_id=uuid4(),
        document_version_id=uuid4(),
        filename="Annual Report FY2025 Consolidated audited.csv",
        document_format=DocumentFormat.CSV,
    )

    assert result.parser_name == "csv"
    assert result.page_count == 1
    assert result.document_metadata["fiscal_periods_observed"] == ["2025"]
    assert result.document_metadata["accounting_basis_observed"] == ["consolidated"]
    assert result.document_metadata["audit_status_observed"] == ["audited"]
    assert result.tables[0].column_headers == ["Metric", "2025", "2024"]
    assert result.tables[0].currency_code == "INR"
    assert result.tables[0].units_by_column == [None, "millions", "millions"]
    assert result.tables[0].provenance[0].source_location["row_start"] == 1


@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
def test_csv_extraction_handles_each_validated_delimiter(delimiter: str) -> None:
    content = f"Metric{delimiter}Value\nRevenue{delimiter}125\n".encode()
    result = extract_document(
        content,
        document_id=uuid4(),
        document_version_id=uuid4(),
        filename="metrics.csv",
        document_format=DocumentFormat.CSV,
    )

    assert result.tables[0].column_headers == ["Metric", "Value"]
    assert result.tables[0].rows[0][0].text == "Revenue"
    assert result.tables[0].rows[0][1].numeric_value == 125


def test_docx_extraction_preserves_table_and_financial_text() -> None:
    result = extract_document(
        _docx_bytes(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        filename="quarterly-results.docx",
        document_format=DocumentFormat.DOCX,
    )

    assert result.parser_name == "docx-xml"
    assert "Quarter ended FY2025" in result.pages[0].text
    assert result.tables[0].column_headers == ["Metric", "USD millions"]
    assert result.tables[0].rows[0][1].numeric_value == 125
    assert result.tables[0].provenance[0].source_location["table_ordinal"] == 1


def test_xlsx_extraction_preserves_sheet_location_values_and_formula_text() -> None:
    result = extract_document(
        _xlsx_bytes(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        filename="results.xlsx",
        document_format=DocumentFormat.XLSX,
    )

    table = result.tables[0]
    assert result.parser_name == "openpyxl"
    assert table.title == "Sheet: Consolidated FY2025"
    assert table.provenance[0].source_location["sheet_name"] == "Consolidated FY2025"
    assert table.rows[0][1].numeric_value == 1250
    assert table.rows[2][1].text == "=SUM(B2:B3)"
    assert result.document_metadata["accounting_basis_observed"] == ["consolidated"]


def test_xlsx_rejects_sheet_and_cell_resource_limits() -> None:
    with pytest.raises(ValueError, match="cell count"):
        extract_tabular_document(
            _xlsx_bytes(),
            document_id=uuid4(),
            document_version_id=uuid4(),
            filename="results.xlsx",
            document_format=DocumentFormat.XLSX,
            settings=FinancialExtractionSettings(max_cells=2),
        )


def test_corrupt_xlsx_fails_instead_of_returning_empty_extraction() -> None:
    with pytest.raises(ValueError, match="corrupt or password-protected"):
        extract_tabular_document(
            b"not a workbook",
            document_id=uuid4(),
            document_version_id=uuid4(),
            filename="results.xlsx",
            document_format=DocumentFormat.XLSX,
        )


def test_csv_numeric_values_with_ambiguous_locale_are_flagged() -> None:
    result = extract_tabular_document(
        b'Metric,Value\nRevenue,"1,234"\n',
        document_id=uuid4(),
        document_version_id=uuid4(),
        filename="results.csv",
        document_format=DocumentFormat.CSV,
    )

    assert any(
        warning.code is ExtractionWarningCode.AMBIGUOUS_VALUES
        for warning in result.tables[0].warnings
    )
