"""Authorized BM25, dense, and hybrid evidence retrieval."""

import math
import time
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from finrag_core.authentication.workspaces import WorkspaceAuthorizationService
from finrag_core.embeddings.service import EmbeddingBatchService, EmbeddingSpace
from finrag_core.persistence.retrieval import DocumentRetrievalRepository
from finrag_core.retrieval.bm25 import BM25Document, BM25Hit, BM25Index
from finrag_core.retrieval.reranking import EvidenceReranker, RerankerError
from finrag_core.retrieval.schemas import (
    EvidenceCitation,
    RetrievalDiagnostics,
    RetrievalFilters,
    RetrievalRequest,
    RetrievalResponse,
    RetrievedEvidence,
)
from finrag_core.retrieval.vector_search import VectorSearchHit

RRF_RANK_CONSTANT = 60


class DenseVectorSearch(Protocol):
    async def search(
        self,
        space: EmbeddingSpace,
        query_vector: Sequence[float],
        *,
        workspace_id: UUID,
        filters: RetrievalFilters,
        limit: int,
    ) -> list[VectorSearchHit]: ...


class RetrievalConfigurationError(RuntimeError):
    """Raised when an explicitly requested retrieval component is not configured."""


class RetrievalServiceError(RuntimeError):
    """Raised when retrieval cannot safely resolve authorized evidence."""


@dataclass
class _Candidate:
    document: BM25Document
    bm25_score: float | None = None
    lexical_coverage: float = 0.0
    dense_score: float | None = None
    fused_score: float = 0.0
    reranker_score: float | None = None

    @property
    def relevance(self) -> float:
        return max(self.lexical_coverage, min(max(self.dense_score or 0.0, 0.0), 1.0))


class RetrievalService:
    def __init__(
        self,
        embeddings: EmbeddingBatchService,
        vector_index: DenseVectorSearch,
        *,
        authorization: WorkspaceAuthorizationService | None = None,
        repository: DocumentRetrievalRepository | None = None,
        reranker: EvidenceReranker | None = None,
        max_bm25_chunks: int = 50_000,
    ) -> None:
        if max_bm25_chunks < 1:
            raise ValueError("max_bm25_chunks must be positive")
        self._embeddings = embeddings
        self._vector_index = vector_index
        self._authorization = authorization or WorkspaceAuthorizationService()
        self._repository = repository or DocumentRetrievalRepository()
        self._reranker = reranker
        self._max_bm25_chunks = max_bm25_chunks

    async def retrieve(
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        request: RetrievalRequest,
    ) -> RetrievalResponse:
        started = time.perf_counter()
        await self._authorization.authorize(
            session,
            user_id=user_id,
            workspace_id=request.workspace_id,
        )
        normalized_query = normalize_query(request.query)

        phase_started = time.perf_counter()
        chunks = await self._repository.load_workspace_chunks(
            session,
            workspace_id=request.workspace_id,
            filters=request.filters,
            max_chunks=self._max_bm25_chunks,
        )
        corpus_load_latency_ms = _elapsed_ms(phase_started)
        chunks_by_id = {chunk.chunk_id: chunk for chunk in chunks}

        bm25_hits = []
        bm25_latency_ms = 0.0
        if request.mode in {"bm25", "hybrid"} and chunks:
            phase_started = time.perf_counter()
            bm25_hits = BM25Index(
                workspace_id=request.workspace_id,
                documents=chunks,
            ).search(normalized_query, limit=request.candidate_k)
            bm25_latency_ms = _elapsed_ms(phase_started)

        dense_hits: list[VectorSearchHit] = []
        dense_latency_ms = 0.0
        query_embedding_latency_ms = 0.0
        if request.mode in {"dense", "hybrid"} and chunks:
            phase_started = time.perf_counter()
            embedded_query = await self._embeddings.embed_query(normalized_query)
            query_embedding_latency_ms = _elapsed_ms(phase_started)
            phase_started = time.perf_counter()
            dense_hits = await self._vector_index.search(
                embedded_query.space,
                embedded_query.vectors[0],
                workspace_id=request.workspace_id,
                filters=request.filters,
                limit=request.candidate_k,
            )
            dense_latency_ms = _elapsed_ms(phase_started)

        phase_started = time.perf_counter()
        candidates = self._fuse(
            request,
            bm25_hits,
            dense_hits,
            chunks_by_id,
        )
        fusion_latency_ms = _elapsed_ms(phase_started)
        fused_candidate_count = len(candidates)

        reason: str | None = None
        if not candidates:
            reason = "no_matching_evidence"
        else:
            candidates = [
                candidate
                for candidate in candidates
                if candidate.relevance >= request.min_relevance
            ]
            if not candidates:
                reason = "below_relevance_threshold"

        reranking_latency_ms = 0.0
        reranked_candidate_count = 0
        if request.rerank and reason is None:
            if self._reranker is None:
                raise RetrievalConfigurationError(
                    "Reranking was requested but no cross-encoder is configured"
                )
            phase_started = time.perf_counter()
            scores = await self._reranker.rerank(
                normalized_query,
                [candidate.document.text for candidate in candidates],
            )
            reranking_latency_ms = _elapsed_ms(phase_started)
            if len(scores) != len(candidates) or any(
                not math.isfinite(score) or not 0 <= score <= 1 for score in scores
            ):
                raise RerankerError("Reranker returned invalid relevance scores")
            for candidate, score in zip(candidates, scores, strict=True):
                candidate.reranker_score = score
            candidates.sort(
                key=lambda item: (
                    -float(item.reranker_score or 0),
                    -item.fused_score,
                    str(item.document.chunk_id),
                )
            )
            reranked_candidate_count = len(candidates)

        if request.rerank and reason is None:
            candidates = [
                candidate
                for candidate in candidates
                if (candidate.reranker_score or 0) >= request.min_relevance
            ]
            if not candidates:
                reason = "below_relevance_threshold"

        selected: list[RetrievedEvidence] = []
        context_parts: list[str] = []
        context_size = 0
        if reason is None:
            for candidate in candidates[: request.top_k]:
                citation = self._citation(candidate.document)
                citation_label = (
                    f"[{len(selected) + 1}] {citation.filename} "
                    f"(document={citation.document_id}, version={citation.document_version_id}, "
                    f"chunk={citation.chunk_id}, page={citation.page_number}"
                )
                if citation.source_table_id is not None:
                    citation_label += f", table={citation.source_table_id}"
                citation_label += ")"
                context_part = f"{citation_label}\n{candidate.document.text}"
                separator = "\n\n" if context_parts else ""
                if (
                    context_size + len(separator) + len(context_part)
                    > request.max_context_characters
                ):
                    continue
                context_parts.append(context_part)
                context_size += len(separator) + len(context_part)
                selected.append(
                    RetrievedEvidence(
                        rank=len(selected) + 1,
                        text=candidate.document.text,
                        citation=citation,
                        relevance_score=(
                            candidate.reranker_score
                            if candidate.reranker_score is not None
                            else candidate.relevance
                        ),
                        bm25_score=candidate.bm25_score,
                        dense_score=candidate.dense_score,
                        reranker_score=candidate.reranker_score,
                        fused_score=candidate.fused_score if request.mode == "hybrid" else None,
                    )
                )
            if not selected:
                reason = "context_limit"

        total_latency_ms = _elapsed_ms(started)
        diagnostics = RetrievalDiagnostics(
            mode=request.mode,
            normalized_query=normalized_query,
            bm25_candidate_count=len(bm25_hits),
            dense_candidate_count=len(dense_hits),
            fused_candidate_count=fused_candidate_count,
            reranked_candidate_count=reranked_candidate_count,
            corpus_load_latency_ms=corpus_load_latency_ms,
            query_embedding_latency_ms=query_embedding_latency_ms,
            bm25_latency_ms=bm25_latency_ms,
            dense_latency_ms=dense_latency_ms,
            fusion_latency_ms=fusion_latency_ms,
            reranking_latency_ms=reranking_latency_ms,
            total_latency_ms=total_latency_ms,
            min_relevance=request.min_relevance,
            insufficient_reason=reason,
        )
        if reason is not None:
            return RetrievalResponse(
                status="insufficient_evidence",
                message="Insufficient relevant evidence was found for this query.",
                evidence=[],
                context="",
                diagnostics=diagnostics,
            )
        return RetrievalResponse(
            status="evidence_found",
            message=f"Retrieved {len(selected)} evidence source(s).",
            evidence=selected,
            context="\n\n".join(context_parts),
            diagnostics=diagnostics,
        )

    @staticmethod
    def _fuse(
        request: RetrievalRequest,
        bm25_hits: list[BM25Hit],
        dense_hits: list[VectorSearchHit],
        chunks_by_id: dict[UUID, BM25Document],
    ) -> list[_Candidate]:
        candidates: dict[UUID, _Candidate] = {}
        if request.mode in {"bm25", "hybrid"}:
            for rank, bm25_hit in enumerate(bm25_hits, start=1):
                document = chunks_by_id.get(bm25_hit.document.chunk_id)
                if document is None:
                    continue
                candidate = candidates.setdefault(
                    document.chunk_id,
                    _Candidate(document=document),
                )
                candidate.bm25_score = bm25_hit.score
                candidate.lexical_coverage = bm25_hit.lexical_coverage
                if request.mode == "hybrid":
                    candidate.fused_score += 1 / (RRF_RANK_CONSTANT + rank)

        if request.mode in {"dense", "hybrid"}:
            seen_dense: set[UUID] = set()
            relevant_dense: list[VectorSearchHit] = []
            for vector_hit in dense_hits:
                if vector_hit.chunk_id not in seen_dense:
                    seen_dense.add(vector_hit.chunk_id)
                    relevant_dense.append(vector_hit)
            for rank, vector_hit in enumerate(relevant_dense, start=1):
                document = chunks_by_id.get(vector_hit.chunk_id)
                if document is None:
                    continue
                candidate = candidates.setdefault(
                    document.chunk_id,
                    _Candidate(document=document),
                )
                candidate.dense_score = min(max(vector_hit.score, 0.0), 1.0)
                if request.mode == "hybrid":
                    candidate.fused_score += 1 / (RRF_RANK_CONSTANT + rank)
        if request.mode == "bm25":
            return sorted(
                candidates.values(),
                key=lambda item: (
                    -(item.bm25_score if item.bm25_score is not None else float("-inf")),
                    str(item.document.chunk_id),
                ),
            )[: request.candidate_k]
        if request.mode == "dense":
            return sorted(
                candidates.values(),
                key=lambda item: (
                    -(item.dense_score if item.dense_score is not None else float("-inf")),
                    str(item.document.chunk_id),
                ),
            )[: request.candidate_k]
        return sorted(
            candidates.values(),
            key=lambda item: (-item.fused_score, str(item.document.chunk_id)),
        )[: request.candidate_k]

    @staticmethod
    def _citation(document: BM25Document) -> EvidenceCitation:
        filename = document.metadata.get("filename")
        content_hash = document.metadata.get("content_hash")
        source_table_id = document.metadata.get("source_table_id")
        document_title = document.metadata.get("document_title")
        document_version = document.metadata.get("document_version")
        try:
            table_id = UUID(source_table_id) if isinstance(source_table_id, str) else None
        except ValueError as exc:
            raise RetrievalServiceError("Stored table citation metadata is invalid") from exc
        if not isinstance(content_hash, str) or not _is_sha256(content_hash):
            raise RetrievalServiceError("Stored chunk content hash is invalid")
        return EvidenceCitation(
            document_id=document.document_id,
            document_version_id=document.document_version_id,
            document_title=(
                document_title
                if isinstance(document_title, str)
                else filename
                if isinstance(filename, str)
                else "document"
            ),
            document_version=document_version if isinstance(document_version, int) else 1,
            chunk_id=document.chunk_id,
            page_number=document.page_number,
            source_table_id=table_id,
            source_type=document.source_type,
            filename=filename if isinstance(filename, str) else "document",
            section=document.section,
            content_hash=content_hash,
        )


def normalize_query(query: str) -> str:
    normalized = " ".join(unicodedata.normalize("NFKC", query).split())
    if not normalized:
        raise ValueError("query must not be empty after normalization")
    if len(normalized) > 4000:
        raise ValueError("query must be at most 4000 characters")
    return normalized


def _elapsed_ms(started: float) -> float:
    return max((time.perf_counter() - started) * 1000, 0.0)


def _is_sha256(value: str) -> bool:
    return len(value) == 64 and all(character in "0123456789abcdef" for character in value)
