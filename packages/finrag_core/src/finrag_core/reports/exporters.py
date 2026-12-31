"""Render immutable financial report data into office-safe export formats."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Final

from finrag_core.reports.schemas import FinancialResearchReport, ReportFormat


@dataclass(frozen=True)
class RenderedReport:
    content: bytes
    content_type: str


_CONTENT_TYPES: Final[dict[ReportFormat, str]] = {
    ReportFormat.PDF: "application/pdf",
    ReportFormat.DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ReportFormat.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _plain(value: str) -> str:
    return " ".join(value.split())


def _excel_safe(value: str | None) -> str:
    normalized = "" if value is None else value
    if normalized.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + normalized
    return normalized


def _report_sections(report: FinancialResearchReport) -> list[tuple[str, str]]:
    return [
        ("Executive summary", report.executive_summary),
        ("Research methodology", report.methodology),
        *[(section.title, section.content) for section in report.analysis_sections],
        *[(section.title, section.content) for section in report.risks_and_observations],
    ]


def _financial_table(report: FinancialResearchReport) -> list[list[str]]:
    rows = [
        [
            "Classification",
            "Metric",
            "Reported value",
            "Reported unit",
            "Normalized value",
            "Normalized unit",
            "Currency",
            "Period",
            "Basis",
            "Status",
        ]
    ]
    for fact in report.financial_highlights:
        rows.append(
            [
                fact.classification,
                fact.metric,
                fact.reported_value or "",
                fact.reported_unit or "",
                fact.normalized_value or "",
                fact.normalized_unit,
                fact.currency or "",
                fact.period,
                fact.accounting_basis,
                fact.status,
            ]
        )
    return rows


def _render_pdf(report: FinancialResearchReport) -> bytes:
    lines = [
        report.title,
        f"Report type: {report.report_type.value}",
        f"Generated: {report.generated_at.isoformat()}",
        "Companies: " + (", ".join(report.company_names) or "Not established by evidence"),
        "Reporting periods: "
        + (", ".join(report.reporting_periods) or "Not established by evidence"),
    ]
    if report.scope_note:
        lines.append(f"Requested focus: {report.scope_note}")
    for title, content in _report_sections(report):
        lines.extend(["", title, content])
    lines.extend(["", "Financial highlights"])
    for row in _financial_table(report):
        lines.append(" | ".join(row))
    calculated = [fact for fact in report.financial_highlights if fact.formula]
    if calculated:
        lines.extend(["", "Calculation audit"])
        for fact in calculated:
            lines.append(f"{fact.metric}: {fact.normalized_value or 'Not calculated'}")
            lines.append(f"Formula: {fact.formula}")
            for item in fact.inputs:
                lines.append(
                    f"Input: {item.metric}={item.reported_value or item.normalized_value or 'missing'} "
                    f"{item.reported_unit or item.normalized_unit} ({item.period})"
                )
            lines.append("Sources: " + ", ".join(map(str, fact.citation_references)))
    lines.extend(["", "Limitations"])
    lines.extend(report.limitations)
    lines.extend(["", "Evidence and source citations"])
    for source in report.citations:
        citation = source.citation
        lines.append(
            f"[{source.reference}] {citation.document_title}, page {citation.page_number}, "
            f"v{citation.document_version}, chunk {citation.chunk_id}, hash {citation.content_hash}"
        )
        if source.excerpt:
            lines.append(source.excerpt)
    if report.appendix:
        lines.extend(["", "Appendix and references"])
        lines.extend(report.appendix)

    def wrap(value: str, width: int = 92) -> list[str]:
        result: list[str] = []
        for paragraph in str(value).replace("\t", " ").splitlines() or [""]:
            words = paragraph.split()
            if not words:
                result.append("")
                continue
            current = ""
            for word in words:
                candidate = word if not current else f"{current} {word}"
                if len(candidate) <= width:
                    current = candidate
                else:
                    result.append(current)
                    current = word
            if current:
                result.append(current)
        return result

    wrapped = [line for value in lines for line in wrap(value)]
    pages: list[list[str]] = []
    for start in range(0, len(wrapped), 48):
        pages.append(wrapped[start : start + 48])
    if not pages:
        pages = [["FINRAG report"]]

    objects: list[bytes] = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [] /Count 0 >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_object_ids: list[int] = []
    for page_index, page_lines in enumerate(pages):
        pdf_commands = ["BT", "/F1 10 Tf", "50 792 Td", "13 TL"]
        for index, line in enumerate(page_lines):
            if index:
                pdf_commands.append("T*")
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            pdf_commands.append(f"({escaped}) Tj")
        pdf_commands.append("ET")
        content_bytes = ("\n".join(pdf_commands)).encode("latin-1", "replace")
        page_object_id = 4 + page_index * 2
        content_object_id = page_object_id + 1
        page_object_ids.append(page_object_id)
        objects.extend(
            [
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_object_id} 0 R >>".encode(),
                f"<< /Length {len(content_bytes)} >>\nstream\n".encode()
                + content_bytes
                + b"\nendstream",
            ]
        )
    objects[1] = (
        f"<< /Type /Pages /Kids [{' '.join(f'{item} 0 R' for item in page_object_ids)}] "
        f"/Count {len(page_object_ids)} >>"
    ).encode()

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for object_id, object_bytes in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{object_id} 0 obj\n".encode())
        pdf.extend(object_bytes)
        pdf.extend(b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode()
    )
    return bytes(pdf)


def _render_docx(report: FinancialResearchReport) -> bytes:
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.shared import Inches, Pt

    document = Document()
    document.core_properties.title = report.title
    document.core_properties.author = "FINRAG"
    document.add_heading(report.title, 0)
    document.add_paragraph(f"Report type: {report.report_type.value}")
    document.add_paragraph(f"Generated: {report.generated_at.isoformat()}")
    document.add_paragraph(
        "Companies: " + (", ".join(report.company_names) or "Not established by evidence")
    )
    document.add_paragraph(
        "Reporting periods: "
        + (", ".join(report.reporting_periods) or "Not established by evidence")
    )
    if report.scope_note:
        document.add_paragraph(f"Requested focus (not independently verified): {report.scope_note}")
    for title, content in _report_sections(report):
        document.add_heading(title, level=1)
        document.add_paragraph(content)
        report_section = next(
            (
                item
                for item in [*report.analysis_sections, *report.risks_and_observations]
                if item.title == title and item.content == content
            ),
            None,
        )
        if report_section and report_section.citation_references:
            document.add_paragraph(
                "Sources: " + ", ".join(f"[{ref}]" for ref in report_section.citation_references)
            )

    document.add_heading("Financial highlights", level=1)
    financial_rows = _financial_table(report)
    table = document.add_table(rows=1, cols=len(financial_rows[0]))
    table.style = "Light Shading Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for index, value in enumerate(financial_rows[0]):
        table.rows[0].cells[index].text = value
    for financial_row in financial_rows[1:]:
        data_cells = table.add_row().cells
        for index, value in enumerate(financial_row):
            data_cells[index].text = value
    for table_row in table.rows:
        for data_cell in table_row.cells:
            for cell_paragraph in data_cell.paragraphs:
                for run in cell_paragraph.runs:
                    run.font.size = Pt(8)
    document.add_heading("Calculation audit", level=1)
    for fact in report.financial_highlights:
        if not fact.formula:
            continue
        document.add_heading(fact.metric, level=2)
        document.add_paragraph(
            f"Result: {fact.normalized_value or 'Not calculated'} {fact.normalized_unit}"
        )
        document.add_paragraph(f"Formula: {fact.formula}")
        for calculation_input in fact.inputs:
            document.add_paragraph(
                f"Input: {calculation_input.metric} — reported "
                f"{calculation_input.reported_value or 'missing'} "
                f"{calculation_input.reported_unit}; normalized "
                f"{calculation_input.normalized_value or 'missing'} "
                f"{calculation_input.normalized_unit}; {calculation_input.period}; "
                f"{calculation_input.accounting_basis}; sources "
                f"{', '.join(map(str, calculation_input.citation_references))}"
            )
    document.add_heading("Limitations", level=1)
    for limitation in report.limitations:
        document.add_paragraph(limitation, style="List Bullet")
    document.add_heading("Evidence and source citations", level=1)
    for source in report.citations:
        citation = source.citation
        document.add_paragraph(
            f"[{source.reference}] {citation.document_title}, page {citation.page_number}, "
            f"version {citation.document_version}"
            + (f", section {citation.section}" if citation.section else "")
            + f", chunk {citation.chunk_id}, hash {citation.content_hash}"
        )
        if source.excerpt:
            document.add_paragraph(source.excerpt)
    if report.appendix:
        document.add_heading("Appendix and references", level=1)
        for appendix_item in report.appendix:
            document.add_paragraph(appendix_item)
    for docx_section in document.sections:
        docx_section.orientation = WD_ORIENT.LANDSCAPE
        docx_section.page_width, docx_section.page_height = (
            docx_section.page_height,
            docx_section.page_width,
        )
        docx_section.left_margin = Inches(0.65)
        docx_section.right_margin = Inches(0.65)
        docx_section.footer.paragraphs[
            0
        ].text = f"FINRAG · Generated {report.generated_at.isoformat()}"
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _render_xlsx(report: FinancialResearchReport) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    summary = workbook.active
    if summary is None:
        raise RuntimeError("Workbook did not create its initial worksheet")
    summary.title = "Summary"
    summary_rows = [
        ("Title", report.title),
        ("Report type", report.report_type.value),
        ("Generated at", report.generated_at.isoformat()),
        ("Companies", ", ".join(report.company_names) or "Not established by evidence"),
        ("Reporting periods", ", ".join(report.reporting_periods) or "Not established by evidence"),
        ("Executive summary", report.executive_summary),
        ("Methodology", report.methodology),
    ]
    if report.scope_note:
        summary_rows.append(("Requested focus (not independently verified)", report.scope_note))
    for title, content in _report_sections(report):
        summary_rows.append((title, content))
    summary_rows.extend(
        (f"Limitation {index}", item) for index, item in enumerate(report.limitations, 1)
    )
    for summary_row in summary_rows:
        summary.append([_excel_safe(summary_row[0]), _excel_safe(summary_row[1])])

    financial = workbook.create_sheet("Financial data")
    for financial_row in _financial_table(report):
        financial.append([_excel_safe(value) for value in financial_row])
    calculations = workbook.create_sheet("Calculation audit")
    calculations.append(
        ["Metric", "Result", "Unit", "Formula", "Status", "Inputs", "Source references"]
    )
    for fact in report.financial_highlights:
        if not fact.formula:
            continue
        inputs = " | ".join(
            f"{item.metric}: reported={item.reported_value or 'missing'} {item.reported_unit}; "
            f"normalized={item.normalized_value or 'missing'} {item.normalized_unit}; "
            f"period={item.period}; basis={item.accounting_basis}"
            for item in fact.inputs
        )
        calculations.append(
            [
                _excel_safe(fact.metric),
                _excel_safe(fact.normalized_value or "Not calculated"),
                _excel_safe(fact.normalized_unit),
                _excel_safe(fact.formula),
                _excel_safe(fact.status),
                _excel_safe(inputs),
                _excel_safe(", ".join(map(str, fact.citation_references))),
            ]
        )
    sources = workbook.create_sheet("Sources")
    sources.append(
        ["Reference", "Document", "Version", "Page", "Section", "Table", "Excerpt", "Content hash"]
    )
    for item in report.citations:
        citation = item.citation
        sources.append(
            [
                item.reference,
                _excel_safe(citation.document_title),
                citation.document_version,
                citation.page_number,
                _excel_safe(citation.section),
                _excel_safe(str(citation.source_table_id) if citation.source_table_id else None),
                _excel_safe(item.excerpt),
                _excel_safe(citation.content_hash),
            ]
        )
    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2" if sheet.max_row > 1 else "A1"
        sheet.auto_filter.ref = sheet.dimensions if sheet.max_row > 1 else None
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="183844")
        for column in sheet.columns:
            column_index = column[0].column
            if column_index is None:
                raise RuntimeError("Workbook contains a column without an index")
            column_letter = get_column_letter(column_index)
            max_length = min(
                60,
                max((len(_plain(str(data_cell.value or ""))) for data_cell in column), default=12),
            )
            sheet.column_dimensions[column_letter].width = max(12, max_length + 2)
        for worksheet_row in sheet.iter_rows():
            for data_cell in worksheet_row:
                data_cell.alignment = Alignment(vertical="top", wrap_text=True)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def render_report(
    report: FinancialResearchReport,
    report_format: ReportFormat,
) -> RenderedReport:
    if report_format == ReportFormat.PDF:
        content = _render_pdf(report)
    elif report_format == ReportFormat.DOCX:
        content = _render_docx(report)
    elif report_format == ReportFormat.XLSX:
        content = _render_xlsx(report)
    else:
        raise ValueError(f"Unsupported report format: {report_format}")
    if not content:
        raise RuntimeError(f"{report_format.value.upper()} renderer returned an empty file")
    return RenderedReport(content=content, content_type=_CONTENT_TYPES[report_format])
