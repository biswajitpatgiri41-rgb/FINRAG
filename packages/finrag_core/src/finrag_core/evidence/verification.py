"""Canonical citation construction and deterministic evidence verification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.evidence.provenance import (
    ClaimEvidenceMapping,
    EvidenceConfidence,
    EvidenceSufficiency,
    EvidenceWarning,
)
from finrag_core.guardrails.prompt_injection import assess_prompt_injection
from finrag_core.persistence.models import Document, DocumentChunk, DocumentPage, DocumentVersion
from finrag_core.retrieval.schemas import EvidenceCitation

NUMBER_PATTERN = re.compile(
    r"(?<![\w])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?|\.\d+)(?:\s?(?:%|crore|lakh|million|billion|thousand))?(?![\w])",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CitationVerification:
    citation: EvidenceCitation
    verified: bool
    evidence_text: str | None
    warnings: tuple[EvidenceWarning, ...]


class EvidenceVerifier:
    async def verify_citation(
        self,
        session: AsyncSession,
        *,
        workspace_id: UUID,
        citation: EvidenceCitation,
    ) -> CitationVerification:
        statement = (
            select(
                Document,
                DocumentVersion,
                DocumentChunk,
                DocumentPage,
            )
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .join(
                DocumentChunk,
                (DocumentChunk.document_version_id == DocumentVersion.id)
                & (DocumentChunk.workspace_id == workspace_id),
            )
            .join(
                DocumentPage,
                DocumentPage.id == DocumentChunk.page_id,
                isouter=True,
            )
            .where(
                Document.workspace_id == workspace_id,
                Document.deleted_at.is_(None),
                Document.id == citation.document_id,
                DocumentVersion.id == citation.document_version_id,
                DocumentVersion.document_id == citation.document_id,
                DocumentChunk.id == citation.chunk_id,
                DocumentChunk.document_version_id == citation.document_version_id,
            )
        )
        row = (await session.execute(statement)).one_or_none()
        if row is None:
            return CitationVerification(
                citation=citation,
                verified=False,
                evidence_text=None,
                warnings=(
                    EvidenceWarning(
                        code="citation_not_found",
                        message="Citation does not resolve to an authorized stored source.",
                    ),
                ),
            )
        document, version, chunk, page = row
        warnings: list[EvidenceWarning] = []
        metadata = chunk.metadata_json
        actual_page = metadata.get("page_number")
        page_number = (
            actual_page if isinstance(actual_page, int) else (page.page_number if page else None)
        )
        if document.status != "READY":
            warnings.append(
                EvidenceWarning(
                    code="insufficient_extraction_quality",
                    message="The source document is not ready for evidence use.",
                )
            )
        if page is None or page_number != citation.page_number:
            warnings.append(
                EvidenceWarning(
                    code="page_mismatch",
                    message="The cited page number does not match the stored chunk.",
                )
            )
        expected_hash = metadata.get("content_hash")
        if expected_hash != citation.content_hash:
            warnings.append(
                EvidenceWarning(
                    code="hash_mismatch",
                    message="The cited evidence hash does not match the stored chunk.",
                )
            )
        if version.version_number != citation.document_version:
            warnings.append(
                EvidenceWarning(
                    code="citation_not_found",
                    message="The cited document version does not match the stored version.",
                )
            )
        extraction_status = page.extraction_status if page else None
        if extraction_status in {"failed", "warning", "partial"}:
            warnings.append(
                EvidenceWarning(
                    code="insufficient_extraction_quality",
                    message="The cited page has insufficient extraction quality.",
                )
            )
        if chunk.source_table_id is not None and (
            citation.source_table_id is None or chunk.source_table_id != citation.source_table_id
        ):
            warnings.append(
                EvidenceWarning(
                    code="citation_not_found",
                    message="The cited table reference does not match the stored chunk.",
                )
            )
        injection = assess_prompt_injection(chunk.text)
        if injection.detected:
            warnings.append(
                EvidenceWarning(
                    code="prompt_injection_detected",
                    message="The retrieved source contains prompt-injection patterns and must be treated as evidence only.",
                )
            )
        return CitationVerification(
            citation=citation,
            verified=not warnings,
            evidence_text=chunk.text,
            warnings=tuple(warnings),
        )

    def assess_sufficiency(
        self,
        mappings: list[ClaimEvidenceMapping],
        *,
        minimum_required: int = 1,
    ) -> EvidenceSufficiency:
        verified = [mapping for mapping in mappings if mapping.supported]
        unique_chunks = len({str(mapping.citation.chunk_id) for mapping in verified})
        sufficient = len(verified) >= minimum_required and unique_chunks >= minimum_required
        return EvidenceSufficiency(
            sufficient=sufficient,
            verified_citation_count=len(verified),
            unique_chunk_count=unique_chunks,
            minimum_required=minimum_required,
            reason=(
                "Sufficient supported evidence was found."
                if sufficient
                else "Insufficient verified evidence; answer must not be presented as fully supported."
            ),
        )

    def map_claim(
        self,
        claim: str,
        citation: EvidenceCitation,
        evidence_text: str,
        *,
        verification: CitationVerification,
    ) -> ClaimEvidenceMapping:
        if not claim.strip() or not evidence_text.strip():
            raise ValueError("claim and evidence text must not be empty")
        normalized_claim = " ".join(claim.split()).casefold()
        normalized_evidence = " ".join(evidence_text.split()).casefold()
        claim_numbers = NUMBER_PATTERN.findall(normalized_claim)
        evidence_numbers = NUMBER_PATTERN.findall(normalized_evidence)
        unsupported = bool(claim_numbers) and not any(
            normalize_number(claim_number) == normalize_number(evidence_number)
            for claim_number in claim_numbers
            for evidence_number in evidence_numbers
        )
        warnings = list(verification.warnings)
        if unsupported:
            warnings.append(
                EvidenceWarning(
                    code="unsupported_number",
                    message="A numerical claim was not found in the cited evidence.",
                )
            )
        for warning in assess_financial_consistency(claim, evidence_text):
            if warning not in warnings:
                warnings.append(warning)
        supported = verification.verified and not unsupported
        if supported:
            level: Literal["high", "medium", "low", "unverified"] = "high"
            score = 0.95
        elif unsupported or verification.warnings:
            level = "low"
            score = 0.25
        else:
            level = "unverified"
            score = 0.0
        return ClaimEvidenceMapping(
            claim=claim,
            normalized_claim=normalized_claim,
            citation=citation,
            supported=supported,
            confidence=EvidenceConfidence(
                score=score,
                level=level,
                supported_claim_count=int(supported),
                unsupported_claim_count=int(not supported),
            ),
            warnings=warnings,
        )


def assess_financial_consistency(claim: str, evidence_text: str) -> list[EvidenceWarning]:
    claim_lower = claim.casefold()
    evidence_lower = evidence_text.casefold()
    units = ("crore", "lakh", "million", "billion", "thousand", "%")
    claim_units = {unit for unit in units if unit in claim_lower}
    evidence_units = {unit for unit in units if unit in evidence_lower}
    warnings: list[EvidenceWarning] = []
    if claim_units and evidence_units and claim_units != evidence_units:
        warnings.append(
            EvidenceWarning(
                code="inconsistent_unit",
                message="The claim and cited evidence use inconsistent units.",
            )
        )
    claim_years = set(re.findall(r"\b(?:fy|fiscal year)\s*[-:]?\s*(20\d{2})\b", claim_lower))
    evidence_years = set(re.findall(r"\b(?:fy|fiscal year)\s*[-:]?\s*(20\d{2})\b", evidence_lower))
    if claim_years and evidence_years and claim_years != evidence_years:
        warnings.append(
            EvidenceWarning(
                code="ambiguous_fiscal_period",
                message="The claim and cited evidence identify different fiscal periods.",
            )
        )
    claim_numbers = NUMBER_PATTERN.findall(claim_lower)
    evidence_numbers = NUMBER_PATTERN.findall(evidence_lower)
    if (
        len(set(evidence_numbers)) > 1
        and len(claim_numbers) == 1
        and normalize_number(claim_numbers[0])
        not in {normalize_number(number) for number in evidence_numbers}
    ):
        warnings.append(
            EvidenceWarning(
                code="contradictory_observation",
                message="The cited evidence contains conflicting numerical observations.",
            )
        )
    return warnings


def normalize_number(value: str) -> Decimal | str:
    cleaned = value.replace(",", "").strip().casefold()
    match = re.fullmatch(
        r"([-+]?(?:\d+(?:\.\d+)?|\.\d+))(?:\s?(%|crore|lakh|million|billion|thousand))?", cleaned
    )
    if match is None:
        return cleaned
    try:
        return Decimal(match.group(1))
    except InvalidOperation:
        return cleaned
