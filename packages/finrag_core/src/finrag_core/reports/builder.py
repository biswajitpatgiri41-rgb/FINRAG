"""Assemble reports only from persisted, citation-verified research outputs."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID

from finrag_core.agents.schemas import ToolExecutionRecord
from finrag_core.retrieval.schemas import EvidenceCitation
from finrag_core.schemas.financial import (
    CompanyComparison,
    FinancialCalculationResult,
    NormalizedFinancialObservation,
)

from .schemas import (
    FinancialResearchReport,
    ReportCalculationInput,
    ReportCitation,
    ReportCreateOptions,
    ReportFinancialFact,
    ReportSection,
)


class ReportEvidenceError(ValueError):
    """The conversation does not contain enough verified evidence for a report."""


def _period_label(period: Mapping[str, object]) -> str:
    period_type = period.get("period_type")
    fiscal_year = period.get("fiscal_year")
    quarter = period.get("fiscal_quarter")
    if not isinstance(fiscal_year, int) or isinstance(fiscal_year, bool):
        return "Reporting period not established"
    if (
        period_type == "fiscal_quarter"
        and isinstance(quarter, int)
        and not isinstance(quarter, bool)
    ):
        return f"FY{fiscal_year} Q{quarter}"
    if period_type == "fiscal_year":
        return f"FY{fiscal_year}"
    start = period.get("start_date")
    end = period.get("end_date")
    if isinstance(start, str) and isinstance(end, str) and start == end:
        return f"At {end} (FY{fiscal_year})"
    return f"FY{fiscal_year} ({start or 'period start unknown'} to {end or 'period end unknown'})"


def _evidence_excerpts(record: ToolExecutionRecord) -> dict[UUID, str]:
    result: dict[UUID, str] = {}
    if record.result is None:
        return result
    evidence = record.result.data.get("evidence")
    if not isinstance(evidence, list):
        return result
    for item in evidence:
        if not isinstance(item, Mapping):
            continue
        raw_citation = item.get("citation")
        text = item.get("text")
        if not isinstance(raw_citation, Mapping) or not isinstance(text, str):
            continue
        try:
            citation = EvidenceCitation.model_validate(raw_citation)
        except ValueError:
            continue
        excerpt = " ".join(text.split())[:3000]
        if excerpt:
            result.setdefault(citation.chunk_id, excerpt)
    return result


def _citations_and_excerpts(
    executions: Sequence[ToolExecutionRecord],
) -> tuple[list[ReportCitation], dict[UUID, int]]:
    citations_by_chunk: dict[UUID, EvidenceCitation] = {}
    excerpts_by_chunk: dict[UUID, str] = {}
    for execution in executions:
        if execution.status != "succeeded" or execution.result is None:
            continue
        for citation in execution.result.verified_citations:
            citations_by_chunk.setdefault(citation.chunk_id, citation)
        for chunk_id, excerpt in _evidence_excerpts(execution).items():
            excerpts_by_chunk.setdefault(chunk_id, excerpt)
    citations = [
        ReportCitation(
            reference=index,
            citation=citation,
            excerpt=excerpts_by_chunk.get(chunk_id),
        )
        for index, (chunk_id, citation) in enumerate(citations_by_chunk.items(), start=1)
    ]
    return citations, {item.citation.chunk_id: item.reference for item in citations}


def _citation_references(
    chunk_ids: Sequence[UUID],
    references_by_chunk: Mapping[UUID, int],
) -> list[int]:
    return sorted({references_by_chunk[item] for item in chunk_ids if item in references_by_chunk})


def _financial_inputs(
    inputs: Sequence[object],
    references_by_chunk: Mapping[UUID, int],
) -> list[ReportCalculationInput]:
    result: list[ReportCalculationInput] = []
    for item in inputs:
        raw = item.model_dump(mode="json") if hasattr(item, "model_dump") else item
        if not isinstance(raw, Mapping):
            continue
        source = raw.get("source")
        chunk_ids = source.get("chunk_ids", []) if isinstance(source, Mapping) else []
        parsed_chunk_ids: list[UUID] = []
        for chunk_id in chunk_ids if isinstance(chunk_ids, list) else []:
            try:
                parsed_chunk_ids.append(UUID(str(chunk_id)))
            except ValueError:
                continue
        period = raw.get("period")
        period_mapping = period if isinstance(period, Mapping) else {}
        result.append(
            ReportCalculationInput(
                metric=str(raw.get("metric", "unspecified")),
                reported_value=(
                    str(raw["reported_value"]) if raw.get("reported_value") is not None else None
                ),
                reported_unit=str(raw.get("reported_unit", "unspecified")),
                normalized_value=str(raw["value"]) if raw.get("value") is not None else None,
                normalized_unit=str(raw.get("unit", "unspecified")),
                currency=str(raw["currency"]) if raw.get("currency") is not None else None,
                period=_period_label(period_mapping),
                accounting_basis=str(raw.get("accounting_basis", "unspecified")),
                citation_references=_citation_references(parsed_chunk_ids, references_by_chunk),
            )
        )
    return result


def _financial_facts(
    executions: Sequence[ToolExecutionRecord],
    references_by_chunk: Mapping[UUID, int],
) -> tuple[list[ReportFinancialFact], list[str], list[str]]:
    facts: list[ReportFinancialFact] = []
    company_names: list[str] = []
    periods: list[str] = []
    for execution in executions:
        if execution.status != "succeeded" or execution.result is None:
            continue
        data = execution.result.data
        if execution.tool_name == "search_financial_observations":
            observations = data.get("observations")
            if not isinstance(observations, list):
                continue
            for value in observations:
                try:
                    observation = NormalizedFinancialObservation.model_validate(value)
                except ValueError:
                    continue
                source_chunk_ids = observation.source.chunk_ids
                fact = ReportFinancialFact(
                    classification="reported",
                    metric=observation.metric.value,
                    reported_value=(
                        str(observation.reported_value)
                        if observation.reported_value is not None
                        else None
                    ),
                    reported_unit=observation.reported_unit,
                    normalized_value=(
                        str(observation.value) if observation.value is not None else None
                    ),
                    normalized_unit=observation.unit.value,
                    currency=observation.currency,
                    period=_period_label(observation.period.model_dump(mode="json")),
                    accounting_basis=observation.accounting_basis.value,
                    citation_references=_citation_references(
                        source_chunk_ids,
                        references_by_chunk,
                    ),
                    status=(
                        "reported" if observation.value is not None else "reported_value_missing"
                    ),
                )
                facts.append(fact)
                company_names.append(observation.company.name)
                periods.append(fact.period)
        elif execution.tool_name == "calculate_financial_metrics":
            try:
                calculation = FinancialCalculationResult.model_validate(data)
            except ValueError:
                continue
            audit_inputs = _financial_inputs(calculation.audit.inputs, references_by_chunk)
            facts.append(
                ReportFinancialFact(
                    classification="calculated",
                    metric=calculation.metric.value,
                    normalized_value=(
                        str(calculation.value) if calculation.value is not None else None
                    ),
                    normalized_unit=calculation.unit.value,
                    currency=(
                        calculation.audit.inputs[0].currency if calculation.audit.inputs else None
                    ),
                    period=(
                        _period_label(calculation.period.model_dump(mode="json"))
                        if calculation.period is not None
                        else "Period not established"
                    ),
                    accounting_basis=(
                        calculation.accounting_basis.value
                        if calculation.accounting_basis is not None
                        else "unspecified"
                    ),
                    formula=calculation.audit.formula,
                    inputs=audit_inputs,
                    citation_references=sorted(
                        {ref for item in audit_inputs for ref in item.citation_references}
                    ),
                    status=calculation.status.value,
                )
            )
            if calculation.company is not None:
                company_names.append(calculation.company.name)
            if calculation.period is not None:
                periods.append(_period_label(calculation.period.model_dump(mode="json")))
        elif execution.tool_name == "compare_companies":
            try:
                comparison = CompanyComparison.model_validate(data)
            except ValueError:
                continue
            audit_inputs = _financial_inputs(comparison.audit.inputs, references_by_chunk)
            facts.append(
                ReportFinancialFact(
                    classification="calculated",
                    metric=f"{comparison.metric.value} comparison difference",
                    normalized_value=(
                        str(comparison.difference) if comparison.difference is not None else None
                    ),
                    normalized_unit=comparison.unit.value,
                    currency=comparison.currency,
                    period=(
                        f"{_period_label(comparison.left_period.model_dump(mode='json'))} vs "
                        f"{_period_label(comparison.right_period.model_dump(mode='json'))}"
                    ),
                    accounting_basis=comparison.accounting_basis.value,
                    formula=comparison.audit.formula,
                    inputs=audit_inputs,
                    citation_references=sorted(
                        {ref for item in audit_inputs for ref in item.citation_references}
                    ),
                    status=comparison.status.value,
                )
            )
            company_names.extend([comparison.left_company.name, comparison.right_company.name])
            periods.extend(
                [
                    _period_label(comparison.left_period.model_dump(mode="json")),
                    _period_label(comparison.right_period.model_dump(mode="json")),
                ]
            )
    return (
        facts,
        list(dict.fromkeys(company_names)),
        list(dict.fromkeys(periods)),
    )


def build_financial_report(
    *,
    report_id: UUID,
    options: ReportCreateOptions,
    answer: str,
    executions: Sequence[ToolExecutionRecord],
    generated_at: datetime | None = None,
) -> FinancialResearchReport:
    answer = " ".join(answer.split())
    if not answer:
        raise ReportEvidenceError("A completed research answer is required.")
    citations, references_by_chunk = _citations_and_excerpts(executions)
    if not citations:
        raise ReportEvidenceError("No verified citations are available for this report.")

    facts, company_names, reporting_periods = _financial_facts(
        executions,
        references_by_chunk,
    )
    all_references = [item.reference for item in citations]
    answer_section = ReportSection(
        title="Saved research conclusion",
        content=answer,
        citation_references=all_references,
    )
    evidence_sections = [
        ReportSection(
            title=execution.tool_name.replace("_", " ").title(),
            content=execution.result.summary,
            citation_references=_citation_references(
                [item.chunk_id for item in execution.result.verified_citations],
                references_by_chunk,
            ),
        )
        for execution in executions
        if execution.status == "succeeded"
        and execution.result is not None
        and execution.result.summary
        and execution.result.verified_citations
        and execution.tool_name != "generate_research_report"
    ]
    analysis_sections = [answer_section, *evidence_sections]
    risk_sections = [answer_section] if options.report_type.value == "risk_assessment" else []
    methodology = (
        "This report assembles a saved FINRAG research conversation. Source passages and "
        "financial observations are included only when their citations were verified by the "
        "research workflow. Any listed calculation is copied from the deterministic calculation "
        "audit, including its formula, inputs, units, periods, and source references. Report "
        "formatting does not perform new arithmetic or infer missing financial values."
    )
    limitations = [
        "Missing financial values were not replaced with zero or estimated.",
        "The report reflects only the selected conversation and its available verified evidence.",
        "Company names and reporting periods are shown only when present in validated financial observations.",
    ]
    if options.custom_focus:
        limitations.append(
            "The requested focus is a user-provided scope note and is not independently verified."
        )
    appendix = [
        f"Calculation: {fact.metric}; formula: {fact.formula}; status: {fact.status}"
        for fact in facts
        if fact.classification == "calculated" and fact.formula is not None
    ]
    return FinancialResearchReport(
        report_id=report_id,
        title=options.title,
        report_type=options.report_type,
        generated_at=generated_at or datetime.now(UTC),
        company_names=list(dict.fromkeys(company_names)),
        reporting_periods=list(dict.fromkeys(reporting_periods)),
        scope_note=options.custom_focus,
        executive_summary=answer,
        methodology=methodology,
        financial_highlights=facts,
        analysis_sections=analysis_sections,
        risks_and_observations=risk_sections,
        limitations=limitations,
        citations=citations,
        appendix=appendix,
    )
