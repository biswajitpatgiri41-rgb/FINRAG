"""Strict, typed and workspace-scoped tools exposed to the research supervisor."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from typing import TypeVar
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.agents.schemas import (
    TOOL_ARGUMENT_SCHEMAS,
    CalculateFinancialMetricsArguments,
    CompareCompaniesArguments,
    CompareFinancialPeriodsArguments,
    GenerateResearchReportArguments,
    ResearchToolResult,
    RetrieveEvidenceArguments,
    SearchDocumentsArguments,
    SearchFinancialObservationsArguments,
    StrictToolArguments,
    ToolExecutionRecord,
    VerifyCitationsArguments,
)
from finrag_core.authentication.workspaces import (
    InsufficientWorkspaceRoleError,
    WorkspaceAuthorizationService,
)
from finrag_core.financial.calculations import calculate_margin, calculate_ratio
from finrag_core.financial.comparisons import compare_companies, compare_financial_periods
from finrag_core.financial.metrics import get_metric_definition
from finrag_core.financial.research import search_financial_observations
from finrag_core.guardrails.prompt_injection import assess_prompt_injection
from finrag_core.observability import record_tool_call, tracer
from finrag_core.persistence.models import (
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentVersion,
)
from finrag_core.providers.base import ChatTool, FunctionDefinition
from finrag_core.retrieval.schemas import EvidenceCitation, RetrievalMode, RetrievalRequest
from finrag_core.retrieval.service import RetrievalService
from finrag_core.schemas.financial import (
    CalculationStatus,
    FinancialMetric,
    NormalizedFinancialObservation,
)

logger = logging.getLogger(__name__)
MAX_TOOL_RESULT_CHARACTERS = 100_000

ArgsT = TypeVar("ArgsT", bound=StrictToolArguments)
ToolHandler = Callable[["ResearchExecutionContext", ArgsT], Awaitable[ResearchToolResult]]
FinancialObservationLoader = Callable[
    ["ResearchExecutionContext", list[UUID]],
    Awaitable[list[NormalizedFinancialObservation]],
]


@dataclass(frozen=True)
class ResearchExecutionContext:
    session: AsyncSession
    user_id: UUID
    workspace_id: UUID
    conversation_id: UUID
    tool_history: list[ToolExecutionRecord]
    document_ids: tuple[UUID, ...] | None = None


@dataclass(frozen=True)
class ResearchToolSpec:
    name: str
    description: str
    arguments: type[StrictToolArguments]
    handler: Callable[
        [ResearchExecutionContext, StrictToolArguments],
        Awaitable[ResearchToolResult],
    ]

    def as_chat_tool(self) -> ChatTool:
        return ChatTool(
            function=FunctionDefinition(
                name=self.name,
                description=self.description,
                parameters=self.arguments.model_json_schema(),
                strict=False,
            )
        )


class ResearchToolRegistry:
    def __init__(
        self,
        handlers: Mapping[
            str,
            Callable[
                [ResearchExecutionContext, StrictToolArguments],
                Awaitable[ResearchToolResult],
            ],
        ],
        *,
        authorization: WorkspaceAuthorizationService | None = None,
        timeout_seconds: float = 20,
        max_result_characters: int = MAX_TOOL_RESULT_CHARACTERS,
    ) -> None:
        if not 0 < timeout_seconds <= 300:
            raise ValueError("timeout_seconds must be greater than 0 and at most 300")
        if not 1 <= max_result_characters <= MAX_TOOL_RESULT_CHARACTERS:
            raise ValueError("max_result_characters must be between 1 and 100000")
        missing = set(TOOL_DESCRIPTIONS) - set(handlers)
        unexpected = set(handlers) - set(TOOL_DESCRIPTIONS)
        if missing or unexpected:
            raise ValueError(
                f"Tool registry mismatch; missing={sorted(missing)}, unexpected={sorted(unexpected)}"
            )
        self._authorization = authorization or WorkspaceAuthorizationService()
        self._timeout_seconds = timeout_seconds
        self._max_result_characters = max_result_characters
        self._specs = {
            name: ResearchToolSpec(
                name=name,
                description=description,
                arguments=TOOL_ARGUMENT_SCHEMAS[name],
                handler=handlers[name],
            )
            for name, description in TOOL_DESCRIPTIONS.items()
        }

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._specs)

    def chat_tools(self, *, allowed_names: Collection[str] | None = None) -> list[ChatTool]:
        return [
            spec.as_chat_tool()
            for name, spec in self._specs.items()
            if allowed_names is None or name in allowed_names
        ]

    async def execute(
        self,
        context: ResearchExecutionContext,
        *,
        tool_call_id: str,
        tool_name: str,
        arguments: dict[str, object],
        timeout_seconds: float | None = None,
    ) -> ToolExecutionRecord:
        started = time.perf_counter()
        tool_label = tool_name if tool_name in self._specs else "unknown"
        with tracer().start_as_current_span("research.tool") as span:
            span.set_attribute("tool.name", tool_label)
            try:
                record = await self._execute(
                    context,
                    tool_call_id=tool_call_id,
                    tool_name=tool_name,
                    arguments=arguments,
                    timeout_seconds=timeout_seconds,
                )
            except Exception as error:
                span.set_attribute("error.type", type(error).__name__)
                record_tool_call(
                    tool_name=tool_label,
                    duration_ms=(time.perf_counter() - started) * 1000,
                    success=False,
                )
                raise
            succeeded = record.status not in {"failed", "rejected"}
            if not succeeded:
                span.set_attribute("error.type", record.error_code or record.status)
            record_tool_call(
                tool_name=tool_label,
                duration_ms=(time.perf_counter() - started) * 1000,
                success=succeeded,
            )
            return record

    async def _execute(
        self,
        context: ResearchExecutionContext,
        *,
        tool_call_id: str,
        tool_name: str,
        arguments: dict[str, object],
        timeout_seconds: float | None = None,
    ) -> ToolExecutionRecord:
        started = time.perf_counter()
        execution_timeout = self._timeout_seconds if timeout_seconds is None else timeout_seconds
        if not 0 < execution_timeout <= 300:
            raise ValueError("timeout_seconds must be greater than 0 and at most 300")
        try:
            await self._authorization.authorize(
                context.session,
                user_id=context.user_id,
                workspace_id=context.workspace_id,
            )
        except InsufficientWorkspaceRoleError:
            return ToolExecutionRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name[:128] or "unknown",
                status="failed",
                error_code="workspace_access_denied",
                duration_ms=_elapsed_ms(started),
            )
        spec = self._specs.get(tool_name)
        if spec is None:
            record = ToolExecutionRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name[:128] or "unknown",
                status="rejected",
                error_code="tool_not_allowed",
                duration_ms=_elapsed_ms(started),
            )
            await _persist_record(context, record)
            return record
        try:
            parsed_arguments = spec.arguments.model_validate(arguments)
        except ValidationError:
            record = ToolExecutionRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                status="rejected",
                error_code="invalid_tool_arguments",
                duration_ms=_elapsed_ms(started),
            )
            await _persist_record(context, record)
            return record
        parsed_json = parsed_arguments.model_dump(mode="json")

        try:
            result = await asyncio.wait_for(
                spec.handler(context, parsed_arguments),
                timeout=execution_timeout,
            )
            if not isinstance(result, ResearchToolResult):
                raise TypeError("Tool handler returned an unsupported result type")
            result_json = result.model_dump(mode="json")
            encoded = json.dumps(result_json, ensure_ascii=True, separators=(",", ":"))
            if len(encoded) > self._max_result_characters:
                raise ToolResultTooLargeError
            record = ToolExecutionRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                status=(
                    "insufficient_evidence"
                    if result.status == "insufficient_evidence" or result.insufficient_evidence
                    else "succeeded"
                ),
                arguments=parsed_json,
                result=result,
                duration_ms=_elapsed_ms(started),
            )
        except TimeoutError:
            record = ToolExecutionRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                status="failed",
                arguments=parsed_json,
                error_code="tool_timeout",
                duration_ms=_elapsed_ms(started),
            )
        except Exception as error:  # noqa: BLE001 - surface tool failures as bounded result records
            error_code = (
                "tool_result_too_large"
                if isinstance(error, ToolResultTooLargeError)
                else "tool_execution_error"
            )
            logger.warning("Research tool failed: name=%s code=%s", tool_name, error_code)
            record = ToolExecutionRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                status="failed",
                arguments=parsed_json,
                error_code=error_code,
                duration_ms=_elapsed_ms(started),
            )
        await _persist_record(context, record)
        return record


class ToolResultTooLargeError(ValueError):
    """Raised when a configured tool produces an excessive model context payload."""


async def _persist_record(
    context: ResearchExecutionContext,
    record: ToolExecutionRecord,
) -> None:
    from finrag_core.agents.conversations import ResearchConversationStore

    result = record.model_dump(mode="json")
    await ResearchConversationStore().persist_tool_execution(
        context.session,
        workspace_id=context.workspace_id,
        conversation_id=context.conversation_id,
        tool_name=record.tool_name,
        status=record.status,
        arguments=record.arguments,
        result=result,
        duration_ms=record.duration_ms,
        tool_call_id=record.tool_call_id,
    )


async def _retrieval_handler(
    service: RetrievalService,
    context: ResearchExecutionContext,
    arguments: SearchDocumentsArguments | RetrieveEvidenceArguments,
    *,
    mode: RetrievalMode,
    top_k: int,
    min_relevance: float,
    rerank: bool,
) -> ResearchToolResult:
    filters = arguments.filters
    if context.document_ids is not None:
        requested_documents = set(filters.document_ids)
        allowed_documents = set(context.document_ids)
        if requested_documents and not requested_documents.issubset(allowed_documents):
            return ResearchToolResult(
                status="insufficient_evidence",
                summary="The requested document filter exceeds the authorized research scope.",
                insufficient_evidence=True,
            )
        filters = filters.model_copy(update={"document_ids": list(context.document_ids)})
    request = RetrievalRequest(
        workspace_id=context.workspace_id,
        query=arguments.query,
        mode=mode,
        top_k=top_k,
        candidate_k=max(top_k, min(top_k * 3, 200)),
        min_relevance=min_relevance,
        filters=filters,
        rerank=rerank,
        max_context_characters=60_000,
    )
    response = await service.retrieve(
        context.session,
        user_id=context.user_id,
        request=request,
    )
    return ResearchToolResult(
        status="succeeded" if response.status == "evidence_found" else "insufficient_evidence",
        summary=response.message,
        data={
            "context": response.context,
            "evidence": [item.model_dump(mode="json") for item in response.evidence],
            "diagnostics": response.diagnostics.model_dump(mode="json"),
        },
        citations=[item.citation for item in response.evidence],
        insufficient_evidence=response.status == "insufficient_evidence",
    )


def retrieval_tool_handlers(
    service: RetrievalService,
) -> dict[
    str, Callable[[ResearchExecutionContext, StrictToolArguments], Awaitable[ResearchToolResult]]
]:
    """Create the two retrieval handlers using the shared authorized retrieval service."""

    async def search(
        context: ResearchExecutionContext, arguments: StrictToolArguments
    ) -> ResearchToolResult:
        if not isinstance(arguments, SearchDocumentsArguments):
            raise TypeError("search_documents arguments were not validated")
        return await _retrieval_handler(
            service,
            context,
            arguments,
            mode="bm25",
            top_k=arguments.limit,
            min_relevance=0,
            rerank=False,
        )

    async def retrieve(
        context: ResearchExecutionContext, arguments: StrictToolArguments
    ) -> ResearchToolResult:
        if not isinstance(arguments, RetrieveEvidenceArguments):
            raise TypeError("retrieve_evidence arguments were not validated")
        return await _retrieval_handler(
            service,
            context,
            arguments,
            mode="hybrid",
            top_k=arguments.top_k,
            min_relevance=arguments.min_relevance,
            rerank=arguments.rerank,
        )

    return {"search_documents": search, "retrieve_evidence": retrieve}


def financial_tool_handlers(
    load_observations: FinancialObservationLoader,
) -> dict[
    str, Callable[[ResearchExecutionContext, StrictToolArguments], Awaitable[ResearchToolResult]]
]:
    """Bind deterministic calculations to a workspace-scoped observation loader."""

    async def load(
        context: ResearchExecutionContext, observation_ids: list[UUID]
    ) -> dict[UUID, NormalizedFinancialObservation]:
        if len(set(observation_ids)) != len(observation_ids):
            raise ValueError("Observation IDs must not contain duplicates.")
        values = await load_observations(context, observation_ids)
        by_id = {item.id: item for item in values}
        if set(by_id) != set(observation_ids):
            raise ValueError("Requested observation is missing or not accessible.")
        if any(item.company.workspace_id != context.workspace_id for item in values):
            raise ValueError("Financial observation workspace mismatch.")
        return by_id

    async def calculate(
        context: ResearchExecutionContext, arguments: StrictToolArguments
    ) -> ResearchToolResult:
        if not isinstance(arguments, CalculateFinancialMetricsArguments):
            raise TypeError("calculate_financial_metrics arguments were not validated")
        values = await load(context, arguments.observation_ids)
        observations = [values[identifier] for identifier in arguments.observation_ids]
        definition = get_metric_definition(arguments.metric)
        if not definition.derived:
            if len(observations) != 1 or observations[0].metric != arguments.metric:
                raise ValueError("Reported metrics require exactly one matching observation.")
            item = observations[0]
            return ResearchToolResult(
                status="succeeded",
                summary=f"Retrieved the reported {item.metric.value} value for FY{item.period.fiscal_year}.",
                data={
                    "metric": item.metric.value,
                    "value": str(item.value) if item.value is not None else None,
                    "unit": item.unit.value,
                    "currency": item.currency,
                    "reported_value": (
                        str(item.reported_value) if item.reported_value is not None else None
                    ),
                    "reported_unit": item.reported_unit,
                    "period": item.period.model_dump(mode="json"),
                    "accounting_basis": item.accounting_basis.value,
                    "source": item.source.model_dump(mode="json"),
                },
                insufficient_evidence=item.value is None,
            )
        if arguments.metric == FinancialMetric.REVENUE_GROWTH:
            if len(observations) != 2 or any(
                item.metric != FinancialMetric.REVENUE for item in observations
            ):
                raise ValueError("Revenue growth requires two revenue observations.")
            ordered = sorted(observations, key=lambda item: item.period.fiscal_year)
            from finrag_core.financial.calculations import calculate_revenue_growth

            result = calculate_revenue_growth(ordered[1], ordered[0])
        elif len(observations) != 2 or {item.metric for item in observations} != set(
            definition.inputs
        ):
            raise ValueError(
                f"{arguments.metric.value} requires one observation for each of "
                f"{', '.join(metric.value for metric in definition.inputs)}."
            )
        elif arguments.metric in {
            FinancialMetric.OPERATING_MARGIN,
            FinancialMetric.NET_PROFIT_MARGIN,
            FinancialMetric.EBITDA_MARGIN,
        }:
            numerator_metric = definition.inputs[0]
            numerator = next(item for item in observations if item.metric == numerator_metric)
            revenue = next(item for item in observations if item.metric == FinancialMetric.REVENUE)
            result = calculate_margin(arguments.metric, numerator, revenue)
        else:
            numerator_metric = definition.inputs[0]
            numerator = next(item for item in observations if item.metric == numerator_metric)
            denominator = next(item for item in observations if item.metric != numerator_metric)
            result = calculate_ratio(arguments.metric, numerator, denominator)
        return ResearchToolResult(
            status=(
                "succeeded"
                if result.status == CalculationStatus.CALCULATED
                else "insufficient_evidence"
            ),
            summary=(
                f"{result.metric.value} was calculated."
                if result.status == CalculationStatus.CALCULATED
                else result.reason or "The calculation could not be completed."
            ),
            data=result.model_dump(mode="json"),
            insufficient_evidence=result.status != CalculationStatus.CALCULATED,
        )

    async def compare(
        context: ResearchExecutionContext, arguments: StrictToolArguments
    ) -> ResearchToolResult:
        if not isinstance(arguments, CompareCompaniesArguments):
            raise TypeError("compare_companies arguments were not validated")
        values = await load(context, arguments.observation_ids)
        left, right = (values[identifier] for identifier in arguments.observation_ids)
        if left.metric != arguments.metric or right.metric != arguments.metric:
            raise ValueError("Both company observations must match the requested metric.")
        result = compare_companies(left, right)
        return ResearchToolResult(
            status=(
                "succeeded"
                if result.status == CalculationStatus.CALCULATED
                else "insufficient_evidence"
            ),
            summary=(
                f"Compared {result.metric.value} for {result.left_company.name} and "
                f"{result.right_company.name}."
                if result.status == CalculationStatus.CALCULATED
                else result.reason or "The company comparison could not be completed."
            ),
            data=result.model_dump(mode="json"),
            insufficient_evidence=result.status != CalculationStatus.CALCULATED,
        )

    async def compare_periods(
        context: ResearchExecutionContext, arguments: StrictToolArguments
    ) -> ResearchToolResult:
        if not isinstance(arguments, CompareFinancialPeriodsArguments):
            raise TypeError("compare_financial_periods arguments were not validated")
        values = await load(context, arguments.observation_ids)
        previous, current = (values[identifier] for identifier in arguments.observation_ids)
        if previous.metric != arguments.metric or current.metric != arguments.metric:
            raise ValueError("Both financial observations must match the requested metric.")
        result = compare_financial_periods(previous, current)
        return ResearchToolResult(
            status=(
                "succeeded"
                if result.status == CalculationStatus.CALCULATED
                else "insufficient_evidence"
            ),
            summary=(
                f"Compared {result.metric.value} across the requested fiscal periods."
                if result.status == CalculationStatus.CALCULATED
                else result.reason or "The period comparison could not be completed."
            ),
            data=result.model_dump(mode="json"),
            insufficient_evidence=result.status != CalculationStatus.CALCULATED,
        )

    return {
        "calculate_financial_metrics": calculate,
        "compare_financial_periods": compare_periods,
        "compare_companies": compare,
    }


async def verify_citations(
    context: ResearchExecutionContext,
    arguments: VerifyCitationsArguments,
) -> ResearchToolResult:
    """Verify every document/version/chunk/page citation against canonical SQL records."""
    verified = []
    rejected = []
    for citation in arguments.citations:
        statement = (
            select(DocumentChunk, DocumentVersion, Document, DocumentPage.page_number)
            .join(
                DocumentVersion,
                (DocumentVersion.workspace_id == DocumentChunk.workspace_id)
                & (DocumentVersion.id == DocumentChunk.document_version_id),
            )
            .join(
                Document,
                (Document.workspace_id == DocumentVersion.workspace_id)
                & (Document.id == DocumentVersion.document_id),
            )
            .outerjoin(
                DocumentPage,
                (DocumentPage.workspace_id == DocumentChunk.workspace_id)
                & (DocumentPage.id == DocumentChunk.page_id),
            )
            .where(
                DocumentChunk.workspace_id == context.workspace_id,
                DocumentChunk.id == citation.chunk_id,
                DocumentChunk.document_version_id == citation.document_version_id,
                DocumentVersion.document_id == citation.document_id,
                Document.status == "READY",
                Document.deleted_at.is_(None),
            )
        )
        row = (await context.session.execute(statement)).one_or_none()
        if row is None:
            rejected.append(str(citation.chunk_id))
            continue
        chunk, version, document, page_number = row
        injection_assessment = assess_prompt_injection(chunk.text)
        metadata = chunk.metadata_json
        expected_page = metadata.get("page_number", page_number)
        expected_hash = metadata.get("content_hash")
        expected_type = metadata.get("source_type", "page_text")
        table_id = str(chunk.source_table_id) if chunk.source_table_id else None
        if (
            not isinstance(expected_page, int)
            or expected_page != citation.page_number
            or expected_hash != citation.content_hash
            or document.original_filename != citation.filename
            or (expected_type == "table") != (citation.source_type == "table")
            or table_id
            != (str(citation.source_table_id) if citation.source_table_id is not None else None)
            or version.id != citation.document_version_id
            or injection_assessment.detected
            or document.status != "READY"
        ):
            rejected.append(str(citation.chunk_id))
            continue
        verified.append(citation)
    return ResearchToolResult(
        status="succeeded" if verified and not rejected else "insufficient_evidence",
        summary=(
            f"Verified {len(verified)} citation(s); {len(rejected)} citation(s) were invalid."
            if not rejected
            else f"Verified {len(verified)} citation(s); rejected {len(rejected)} citation(s)."
        ),
        data={"rejected_chunk_ids": rejected},
        verified_citations=verified,
        insufficient_evidence=bool(rejected) or not verified,
    )


def verification_tool_handlers() -> dict[
    str, Callable[[ResearchExecutionContext, StrictToolArguments], Awaitable[ResearchToolResult]]
]:
    async def verify(
        context: ResearchExecutionContext, arguments: StrictToolArguments
    ) -> ResearchToolResult:
        if not isinstance(arguments, VerifyCitationsArguments):
            raise TypeError("verify_citations arguments were not validated")
        return await verify_citations(context, arguments)

    return {"verify_citations": verify}


async def search_financial_observation_records(
    context: ResearchExecutionContext,
    arguments: SearchFinancialObservationsArguments,
) -> ResearchToolResult:
    observations = await search_financial_observations(
        context.session,
        workspace_id=context.workspace_id,
        company_query=arguments.company_query,
        metrics=arguments.metrics,
        fiscal_year=arguments.fiscal_year,
        fiscal_quarter=arguments.fiscal_quarter,
        limit=arguments.limit,
    )
    if context.document_ids is not None:
        allowed_documents = set(context.document_ids)
        observations = [
            observation
            for observation in observations
            if observation.source.document_id in allowed_documents
        ]
    source_chunks: dict[UUID, set[tuple[UUID, UUID]]] = {}
    for observation in observations:
        source = observation.source
        if source.document_id is None or source.document_version_id is None:
            continue
        for chunk_id in source.chunk_ids:
            source_chunks.setdefault(chunk_id, set()).add(
                (source.document_id, source.document_version_id)
            )
    citations_by_chunk: dict[UUID, EvidenceCitation] = {}
    if source_chunks:
        statement = (
            select(DocumentChunk, DocumentVersion, Document)
            .join(
                DocumentVersion,
                (DocumentVersion.workspace_id == DocumentChunk.workspace_id)
                & (DocumentVersion.id == DocumentChunk.document_version_id),
            )
            .join(
                Document,
                (Document.workspace_id == DocumentVersion.workspace_id)
                & (Document.id == DocumentVersion.document_id),
            )
            .where(
                DocumentChunk.workspace_id == context.workspace_id,
                DocumentChunk.id.in_(source_chunks),
                Document.status == "READY",
                Document.deleted_at.is_(None),
            )
        )
        for chunk, version, document in (await context.session.execute(statement)).all():
            metadata = chunk.metadata_json
            page_number = metadata.get("page_number")
            content_hash = metadata.get("content_hash")
            source_type = metadata.get("source_type", "page_text")
            section = metadata.get("section")
            document_title = document.metadata_json.get("title")
            if (
                not isinstance(page_number, int)
                or isinstance(page_number, bool)
                or not isinstance(content_hash, str)
                or not isinstance(source_type, str)
                or source_chunks[chunk.id] != {(version.document_id, version.id)}
            ):
                continue
            citations_by_chunk[chunk.id] = EvidenceCitation(
                document_id=document.id,
                document_version_id=version.id,
                document_title=(
                    document_title
                    if isinstance(document_title, str)
                    else document.original_filename
                ),
                document_version=version.version_number,
                chunk_id=chunk.id,
                page_number=page_number,
                source_table_id=chunk.source_table_id,
                source_type=source_type,
                filename=document.original_filename,
                section=section if isinstance(section, str) else None,
                content_hash=content_hash,
            )
    citations = list(citations_by_chunk.values())
    verification = (
        await verify_citations(
            context,
            VerifyCitationsArguments(citations=citations),
        )
        if citations
        else ResearchToolResult(
            status="insufficient_evidence",
            summary="No document-backed financial observations were found.",
            insufficient_evidence=True,
        )
    )
    verified_chunk_ids = {item.chunk_id for item in verification.verified_citations}
    supported_observations = [
        observation
        for observation in observations
        if any(chunk_id in verified_chunk_ids for chunk_id in observation.source.chunk_ids)
    ]
    return ResearchToolResult(
        status="succeeded" if supported_observations else "insufficient_evidence",
        summary=(
            f"Found {len(supported_observations)} financial observation(s) with verified "
            "document evidence."
            if supported_observations
            else "No financial observations with verifiable document evidence were found."
        ),
        data={
            "observations": [
                observation.model_dump(mode="json") for observation in supported_observations
            ]
        },
        citations=verification.verified_citations,
        verified_citations=verification.verified_citations,
        insufficient_evidence=not supported_observations,
    )


def financial_observation_search_handler() -> Callable[
    [ResearchExecutionContext, StrictToolArguments], Awaitable[ResearchToolResult]
]:
    async def search(
        context: ResearchExecutionContext,
        arguments: StrictToolArguments,
    ) -> ResearchToolResult:
        if not isinstance(arguments, SearchFinancialObservationsArguments):
            raise TypeError("search_financial_observations arguments were not validated")
        return await search_financial_observation_records(context, arguments)

    return search


async def generate_research_report(
    context: ResearchExecutionContext,
    arguments: GenerateResearchReportArguments,
    *,
    tool_history: list[ToolExecutionRecord],
) -> ResearchToolResult:
    """Build a citation-bound report only from previous verified tool outputs."""
    if not isinstance(arguments, GenerateResearchReportArguments):
        raise TypeError("generate_research_report arguments were not validated")
    citations: dict[UUID, EvidenceCitation] = {}
    findings: list[str] = []
    for record in tool_history:
        if record.status != "succeeded" or record.result is None:
            continue
        for citation in record.result.verified_citations:
            citations[citation.chunk_id] = citation
        if record.result.summary:
            findings.append(record.result.summary)
    if not citations:
        return ResearchToolResult(
            status="insufficient_evidence",
            summary="Cannot generate a sourced report because no citations were verified.",
            insufficient_evidence=True,
        )
    unique_findings = list(dict.fromkeys(findings))
    citation_lines = [
        f"- [{citation.filename}, p. {citation.page_number}] "
        f"(document {citation.document_id}, chunk {citation.chunk_id})"
        for citation in citations.values()
        if hasattr(citation, "filename")
    ]
    report = (
        f"# {arguments.title}\n\n## Findings\n"
        + "\n".join(f"- {finding}" for finding in unique_findings)
        + "\n\n## Verified sources\n"
        + "\n".join(citation_lines)
    )
    if arguments.format == "brief":
        report = report[:12000]
    return ResearchToolResult(
        status="succeeded",
        summary=f"Generated a report from {len(citations)} verified citation(s).",
        data={"report": report, "citation_count": len(citations)},
        verified_citations=list(citations.values()),
    )


def report_tool_handler(
    tool_history_provider: Callable[[], list[ToolExecutionRecord]] | None = None,
) -> Callable[[ResearchExecutionContext, StrictToolArguments], Awaitable[ResearchToolResult]]:
    async def generate(
        context: ResearchExecutionContext, arguments: StrictToolArguments
    ) -> ResearchToolResult:
        if not isinstance(arguments, GenerateResearchReportArguments):
            raise TypeError("generate_research_report arguments were not validated")
        return await generate_research_report(
            context,
            arguments,
            tool_history=(
                tool_history_provider()
                if tool_history_provider is not None
                else context.tool_history
            ),
        )

    return generate


def build_research_tool_handlers(
    retrieval_service: RetrievalService,
    load_observations: FinancialObservationLoader,
) -> dict[
    str, Callable[[ResearchExecutionContext, StrictToolArguments], Awaitable[ResearchToolResult]]
]:
    handlers = retrieval_tool_handlers(retrieval_service)
    handlers.update(financial_tool_handlers(load_observations))
    handlers["search_financial_observations"] = financial_observation_search_handler()
    handlers.update(verification_tool_handlers())
    handlers["generate_research_report"] = report_tool_handler()
    return handlers


TOOL_DESCRIPTIONS: dict[str, str] = {
    "search_documents": "Search authorized workspace documents for relevant passages.",
    "retrieve_evidence": "Retrieve ranked evidence with source citations and diagnostics.",
    "search_financial_observations": (
        "Find exact-company, workspace-scoped stored financial observations for the requested "
        "metrics and periods. Returns only observations whose source chunks resolve to verified "
        "documents; use returned IDs for deterministic calculations. Derived metrics require "
        "their documented input metrics."
    ),
    "calculate_financial_metrics": (
        "Calculate a metric deterministically from workspace financial observation IDs."
    ),
    "compare_financial_periods": (
        "Compare two periods for one company using sourced observations; returns the absolute "
        "difference, percent change, units, accounting basis, and calculation inputs."
    ),
    "compare_companies": (
        "Compare two companies using workspace financial observation IDs and aligned periods."
    ),
    "verify_citations": (
        "Verify document, version, chunk, page, and table citations against stored sources."
    ),
    "generate_research_report": (
        "Generate a report using findings and citations verified earlier in this conversation."
    ),
}


def _elapsed_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000))
