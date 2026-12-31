from io import BytesIO
from uuid import uuid4

import pytest
from docx import Document as WordDocument
from finrag_core.agents.schemas import ResearchToolResult, ToolExecutionRecord
from finrag_core.reports import (
    ReportCalculationInput,
    ReportCreateOptions,
    ReportEvidenceError,
    ReportFinancialFact,
    ReportFormat,
    ReportType,
    build_financial_report,
    render_report,
)
from finrag_core.retrieval.schemas import EvidenceCitation
from openpyxl import load_workbook
from pypdf import PdfReader


def _citation() -> EvidenceCitation:
    return EvidenceCitation(
        document_id=uuid4(),
        document_version_id=uuid4(),
        document_title="Annual report",
        document_version=2,
        chunk_id=uuid4(),
        page_number=12,
        source_table_id=None,
        source_type="page_text",
        filename="annual-report.pdf",
        section="Results",
        content_hash="a" * 64,
    )


def _execution(citation: EvidenceCitation) -> ToolExecutionRecord:
    return ToolExecutionRecord(
        tool_call_id="call-1",
        tool_name="retrieve_evidence",
        status="succeeded",
        result=ResearchToolResult(
            status="succeeded",
            summary="The annual report states that revenue was reported in USD millions.",
            data={
                "evidence": [
                    {
                        "citation": citation.model_dump(mode="json"),
                        "text": "Revenue was USD 100 million for FY2025.",
                    }
                ]
            },
            citations=[citation],
            verified_citations=[citation],
        ),
    )


def _report():
    citation = _citation()
    options = ReportCreateOptions(
        title='=HYPERLINK("https://example.test","Report")',
        report_type=ReportType.RATIO_ANALYSIS,
        formats=[ReportFormat.PDF, ReportFormat.DOCX, ReportFormat.XLSX],
    )
    report = build_financial_report(
        report_id=uuid4(),
        options=options,
        answer="Revenue was reported as USD 100 million for FY2025.",
        executions=[_execution(citation)],
    )
    report.financial_highlights.append(
        ReportFinancialFact(
            classification="calculated",
            metric="Current ratio",
            normalized_value="1.25",
            normalized_unit="ratio",
            period="FY2025",
            accounting_basis="consolidated",
            formula="current assets / current liabilities",
            inputs=[
                ReportCalculationInput(
                    metric="Current assets",
                    reported_value="250",
                    reported_unit="USD million",
                    normalized_value="250",
                    normalized_unit="USD million",
                    currency="USD",
                    period="FY2025",
                    accounting_basis="consolidated",
                    citation_references=[1],
                )
            ],
            citation_references=[1],
            status="calculated",
        )
    )
    return report


def test_report_builder_requires_verified_source_citations() -> None:
    execution = _execution(_citation())
    assert execution.result is not None
    execution.result.verified_citations.clear()

    with pytest.raises(ReportEvidenceError, match="No verified citations"):
        build_financial_report(
            report_id=uuid4(),
            options=ReportCreateOptions(
                title="Report",
                report_type=ReportType.COMPANY_OVERVIEW,
                formats=[ReportFormat.PDF],
            ),
            answer="A result without verified support.",
            executions=[execution],
        )


def test_report_builder_preserves_provenance_and_does_not_invent_financial_values() -> None:
    report = _report()

    assert report.citations[0].citation.page_number == 12
    assert report.citations[0].citation.document_version == 2
    assert report.citations[0].excerpt == "Revenue was USD 100 million for FY2025."
    assert report.financial_highlights[0].classification == "calculated"
    assert report.financial_highlights[0].formula == "current assets / current liabilities"
    assert report.financial_highlights[0].inputs[0].reported_value == "250"
    assert report.limitations


@pytest.mark.parametrize(
    ("report_format", "expected_type"),
    [
        (ReportFormat.PDF, "application/pdf"),
        (
            ReportFormat.DOCX,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            ReportFormat.XLSX,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    ],
)
def test_export_formats_include_citations_and_calculation_audit(
    report_format: ReportFormat,
    expected_type: str,
) -> None:
    rendered = render_report(_report(), report_format)

    assert rendered.content
    assert rendered.content_type == expected_type
    if report_format == ReportFormat.PDF:
        pdf = PdfReader(BytesIO(rendered.content))
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        assert "Annual report" in text
        assert "page" in text.lower()
        assert "current assets / current liabilities" in text
    elif report_format == ReportFormat.DOCX:
        word = WordDocument(BytesIO(rendered.content))
        text = "\n".join(paragraph.text for paragraph in word.paragraphs)
        assert "Evidence and source citations" in text
        assert "current assets / current liabilities" in text
        assert "Revenue was USD 100 million" in text
    else:
        workbook = load_workbook(BytesIO(rendered.content), data_only=False)
        assert workbook["Sources"]["B2"].value == "Annual report"
        assert workbook["Sources"]["D2"].value == 12
        assert workbook["Calculation audit"]["D2"].value == "current assets / current liabilities"
        assert workbook["Calculation audit"]["B2"].value == "1.25"
        assert workbook["Summary"]["B1"].value.startswith("'=")
        assert workbook["Summary"]["B1"].data_type == "s"
