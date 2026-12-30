import json
import math
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import TypedDict
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from finrag_core.authentication.workspaces import InsufficientWorkspaceRoleError
from finrag_core.documents.status import DocumentStatus
from finrag_core.embeddings.service import EmbeddingBatchService, EmbeddingSpace
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import (
    Base,
    Document,
    DocumentChunk,
    DocumentPage,
    DocumentVersion,
    User,
    Workspace,
)
from finrag_core.providers.embeddings import (
    EmbeddingInputType,
    EmbeddingResponse,
)
from finrag_core.retrieval.benchmark import (
    RetrievalBenchmarkSample,
    evaluate_retrieval,
)
from finrag_core.retrieval.reranking import CrossEncoderReranker, RerankerError
from finrag_core.retrieval.schemas import (
    EvidenceCitation,
    RetrievalDiagnostics,
    RetrievalFilters,
    RetrievalMode,
    RetrievalRequest,
    RetrievalResponse,
    RetrievedEvidence,
)
from finrag_core.retrieval.service import (
    RetrievalConfigurationError,
    RetrievalService,
    normalize_query,
)
from finrag_core.retrieval.vector_search import (
    QdrantVectorIndex,
    VectorSearchHit,
)
from pydantic import ValidationError
from sqlalchemy import event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.ext.asyncio import AsyncSession

WORKSPACE_ID = UUID("de4d4ed1-e7ef-4846-8b2f-635d1bc1fc9b")


class RetrievalEnvironment(TypedDict):
    database: Database
    owner_id: UUID
    workspace_id: UUID
    first_chunk: UUID
    first_document: UUID
    first_version: UUID
    second_chunk: UUID
    second_document: UUID
    second_version: UUID
    excluded_chunk: UUID


@pytest_asyncio.fixture
async def retrieval_environment(tmp_path: Path) -> AsyncIterator[RetrievalEnvironment]:
    database = Database(f"sqlite+aiosqlite:///{(tmp_path / 'retrieval.db').as_posix()}")

    @event.listens_for(database.engine.sync_engine, "connect")
    def enable_foreign_keys(connection: DBAPIConnection, _: object) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    owner = User(email="retrieval-owner@example.test", display_name="Retrieval Owner")
    workspace = Workspace(
        id=WORKSPACE_ID,
        owner=owner,
        name="Retrieval workspace",
        slug="retrieval-workspace",
    )
    session_factory = database.session_factory
    async with session_factory() as session:
        session.add_all([owner, workspace])
        await session.flush()
        first = await _insert_chunk(
            session,
            workspace_id=workspace.id,
            owner_id=owner.id,
            filename="annual-report.pdf",
            text="Revenue increased 18 percent in fiscal 2025.",
            page_number=4,
            chunk_metadata={"section": "Income Statement"},
        )
        second = await _insert_chunk(
            session,
            workspace_id=workspace.id,
            owner_id=owner.id,
            filename="cash-flow.pdf",
            text="Operating cash flow remained stable at 60 million.",
            page_number=9,
            chunk_metadata={"section": "Cash Flows"},
        )
        excluded = await _insert_chunk(
            session,
            workspace_id=workspace.id,
            owner_id=owner.id,
            filename="processing.pdf",
            text="Revenue should not be returned while processing.",
            page_number=1,
            status=DocumentStatus.INDEXING.value,
        )
        await session.commit()

    yield {
        "database": database,
        "owner_id": owner.id,
        "workspace_id": workspace.id,
        "first_chunk": first[0],
        "first_document": first[1],
        "first_version": first[2],
        "second_chunk": second[0],
        "second_document": second[1],
        "second_version": second[2],
        "excluded_chunk": excluded[0],
    }
    await database.dispose()


async def _insert_chunk(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    owner_id: UUID,
    filename: str,
    text: str,
    page_number: int,
    chunk_metadata: dict[str, object] | None = None,
    status: str = DocumentStatus.READY.value,
) -> tuple[UUID, UUID, UUID]:
    document = Document(
        workspace_id=workspace_id,
        uploaded_by_user_id=owner_id,
        original_filename=filename,
        storage_key=f"{uuid4().hex}.pdf",
        media_type="application/pdf",
        status=status,
    )
    session.add(document)
    await session.flush()
    version = DocumentVersion(
        workspace_id=workspace_id,
        document_id=document.id,
        version_number=1,
        content_hash="a" * 64,
        byte_size=100,
        parser_name="pymupdf",
    )
    session.add(version)
    await session.flush()
    page = DocumentPage(
        workspace_id=workspace_id,
        document_version_id=version.id,
        page_number=page_number,
        text=text,
    )
    session.add(page)
    await session.flush()
    chunk = DocumentChunk(
        workspace_id=workspace_id,
        document_version_id=version.id,
        page_id=page.id,
        source_table_id=None,
        chunk_index=0,
        text=text,
        token_count=len(text.split()),
        metadata_json={
            "page_number": page_number,
            "source_type": "page_text",
            "content_hash": "b" * 64,
            "embedding_provider": "test",
            "embedding_model": "retrieval-test",
            "indexing_version": "1",
            **(chunk_metadata or {}),
        },
    )
    session.add(chunk)
    await session.flush()
    return chunk.id, document.id, version.id


class _QueryEmbeddingProvider:
    provider_name = "test"
    model_name = "retrieval-test"

    def __init__(self) -> None:
        self.input_types: list[EmbeddingInputType] = []

    async def embed(
        self,
        texts: Sequence[str],
        *,
        input_type: EmbeddingInputType = "document",
    ) -> EmbeddingResponse:
        self.input_types.append(input_type)
        return EmbeddingResponse(
            provider=self.provider_name,
            model=self.model_name,
            vectors=[[0.5, 0.5] for _ in texts],
            latency_ms=1,
        )

    async def aclose(self) -> None:
        return None


class _StaticVectorIndex:
    def __init__(self, hits: list[VectorSearchHit]) -> None:
        self.hits = hits
        self.workspace_id: UUID | None = None
        self.filters: RetrievalFilters | None = None

    async def search(
        self,
        space: EmbeddingSpace,
        query_vector: Sequence[float],
        *,
        workspace_id: UUID,
        filters: RetrievalFilters,
        limit: int,
    ) -> list[VectorSearchHit]:
        assert space == EmbeddingSpace(provider="test", model="retrieval-test", dimension=2)
        assert list(query_vector) == [0.5, 0.5]
        self.workspace_id = workspace_id
        self.filters = filters
        return self.hits[:limit]


class _StaticReranker:
    def __init__(self, scores: list[float]) -> None:
        self.scores = scores

    async def rerank(self, query: str, documents: Sequence[str]) -> list[float]:
        assert query == "revenue fiscal 2025"
        assert len(documents) == len(self.scores)
        return self.scores


def _service(
    hits: list[VectorSearchHit],
    *,
    reranker: _StaticReranker | None = None,
) -> tuple[RetrievalService, _QueryEmbeddingProvider, _StaticVectorIndex]:
    provider = _QueryEmbeddingProvider()
    vector_index = _StaticVectorIndex(hits)
    service = RetrievalService(
        EmbeddingBatchService(provider),
        vector_index,
        reranker=reranker,
    )
    return service, provider, vector_index


@pytest.mark.asyncio
async def test_hybrid_retrieval_fuses_deduplicates_and_preserves_citations(
    retrieval_environment: RetrievalEnvironment,
) -> None:
    first_id = retrieval_environment["first_chunk"]
    second_id = retrieval_environment["second_chunk"]
    assert isinstance(first_id, UUID)
    assert isinstance(second_id, UUID)
    service, provider, _ = _service(
        [
            VectorSearchHit(chunk_id=second_id, score=0.95),
            VectorSearchHit(chunk_id=first_id, score=0.78),
            VectorSearchHit(chunk_id=first_id, score=0.70),
        ]
    )
    database = retrieval_environment["database"]
    assert isinstance(database, Database)
    async with database.session_factory() as session:
        response = await service.retrieve(
            session,
            user_id=retrieval_environment["owner_id"],
            request=RetrievalRequest(
                workspace_id=retrieval_environment["workspace_id"],
                query="  Revenue   fiscal 2025 ",
                mode="hybrid",
                rerank=False,
                top_k=3,
                candidate_k=5,
            ),
        )

    assert response.status == "evidence_found"
    assert len(response.evidence) == 2
    assert response.evidence[0].citation.chunk_id == first_id
    assert response.evidence[0].citation.filename == "annual-report.pdf"
    assert response.evidence[0].citation.page_number == 4
    assert response.evidence[0].citation.content_hash == "b" * 64
    assert response.evidence[0].bm25_score is not None
    assert response.evidence[0].dense_score == 0.78
    assert response.evidence[0].fused_score == pytest.approx(1 / 61 + 1 / 62)
    assert "[1] annual-report.pdf" in response.context
    assert f"chunk={first_id}" in response.context
    assert response.diagnostics.bm25_candidate_count == 1
    assert response.diagnostics.dense_candidate_count == 3
    assert response.diagnostics.fused_candidate_count == 2
    assert provider.input_types == ["query"]
    assert response.diagnostics.total_latency_ms >= response.diagnostics.reranking_latency_ms


@pytest.mark.asyncio
async def test_retrieval_filters_ready_chunks_and_rejects_other_workspace(
    retrieval_environment: RetrievalEnvironment,
) -> None:
    first_id = retrieval_environment["first_chunk"]
    second_id = retrieval_environment["second_chunk"]
    excluded_id = retrieval_environment["excluded_chunk"]
    assert isinstance(first_id, UUID)
    assert isinstance(second_id, UUID)
    assert isinstance(excluded_id, UUID)
    service, _, vector_index = _service(
        [
            VectorSearchHit(chunk_id=second_id, score=0.99),
            VectorSearchHit(chunk_id=first_id, score=0.8),
        ]
    )
    database = retrieval_environment["database"]
    assert isinstance(database, Database)
    filters = RetrievalFilters(
        document_ids=[retrieval_environment["first_document"]],
        page_number_from=4,
        source_types=["page_text"],
        sections=["Income Statement"],
    )
    async with database.session_factory() as session:
        response = await service.retrieve(
            session,
            user_id=retrieval_environment["owner_id"],
            request=RetrievalRequest(
                workspace_id=retrieval_environment["workspace_id"],
                query="revenue",
                mode="dense",
                filters=filters,
                rerank=False,
            ),
        )
    assert response.status == "evidence_found"
    assert [item.citation.chunk_id for item in response.evidence] == [first_id]
    assert vector_index.filters == filters
    assert excluded_id not in [item.citation.chunk_id for item in response.evidence]

    async with database.session_factory() as session:
        with pytest.raises(InsufficientWorkspaceRoleError):
            await service.retrieve(
                session,
                user_id=uuid4(),
                request=RetrievalRequest(
                    workspace_id=retrieval_environment["workspace_id"],
                    query="revenue",
                    mode="bm25",
                    rerank=False,
                ),
            )


@pytest.mark.asyncio
async def test_retrieval_returns_insufficient_evidence_instead_of_unmatched_chunks(
    retrieval_environment: RetrievalEnvironment,
) -> None:
    service, _, _ = _service([])
    database = retrieval_environment["database"]
    assert isinstance(database, Database)
    async with database.session_factory() as session:
        response = await service.retrieve(
            session,
            user_id=retrieval_environment["owner_id"],
            request=RetrievalRequest(
                workspace_id=retrieval_environment["workspace_id"],
                query="unrelated legal litigation",
                mode="hybrid",
                rerank=False,
            ),
        )
    assert response.status == "insufficient_evidence"
    assert response.evidence == []
    assert response.context == ""
    assert response.diagnostics.insufficient_reason == "no_matching_evidence"
    assert response.message == "Insufficient relevant evidence was found for this query."


@pytest.mark.asyncio
async def test_retrieval_relevance_threshold_blocks_weak_lexical_matches(
    retrieval_environment: RetrievalEnvironment,
) -> None:
    service, _, _ = _service([])
    database = retrieval_environment["database"]
    assert isinstance(database, Database)
    async with database.session_factory() as session:
        response = await service.retrieve(
            session,
            user_id=retrieval_environment["owner_id"],
            request=RetrievalRequest(
                workspace_id=retrieval_environment["workspace_id"],
                query="revenue nonexistent",
                mode="bm25",
                min_relevance=0.75,
                rerank=False,
            ),
        )
    assert response.status == "insufficient_evidence"
    assert response.diagnostics.insufficient_reason == "below_relevance_threshold"


@pytest.mark.asyncio
async def test_reranking_reorders_and_applies_relevance_threshold(
    retrieval_environment: RetrievalEnvironment,
) -> None:
    first_id = retrieval_environment["first_chunk"]
    second_id = retrieval_environment["second_chunk"]
    assert isinstance(first_id, UUID)
    assert isinstance(second_id, UUID)
    service, _, _ = _service(
        [
            VectorSearchHit(chunk_id=first_id, score=0.80),
            VectorSearchHit(chunk_id=second_id, score=0.78),
        ],
        reranker=_StaticReranker([0.2, 0.92]),
    )
    database = retrieval_environment["database"]
    assert isinstance(database, Database)
    async with database.session_factory() as session:
        response = await service.retrieve(
            session,
            user_id=retrieval_environment["owner_id"],
            request=RetrievalRequest(
                workspace_id=retrieval_environment["workspace_id"],
                query="revenue fiscal 2025",
                mode="dense",
                min_relevance=0.5,
                rerank=True,
                top_k=1,
                candidate_k=5,
            ),
        )
    assert response.status == "evidence_found"
    assert len(response.evidence) == 1
    assert response.evidence[0].citation.chunk_id == second_id
    assert response.evidence[0].relevance_score == 0.92
    assert response.evidence[0].reranker_score == 0.92
    assert response.diagnostics.reranked_candidate_count == 2


@pytest.mark.asyncio
async def test_requested_reranking_fails_when_no_reranker_is_configured(
    retrieval_environment: RetrievalEnvironment,
) -> None:
    chunk_id = retrieval_environment["first_chunk"]
    service, _, _ = _service([VectorSearchHit(chunk_id=chunk_id, score=0.9)])
    database = retrieval_environment["database"]
    async with database.session_factory() as session:
        with pytest.raises(RetrievalConfigurationError, match="no cross-encoder"):
            await service.retrieve(
                session,
                user_id=retrieval_environment["owner_id"],
                request=RetrievalRequest(
                    workspace_id=retrieval_environment["workspace_id"],
                    query="revenue",
                    mode="dense",
                    rerank=True,
                ),
            )


def test_query_normalization_and_typed_filter_validation() -> None:
    assert normalize_query("  Ｒｅｖｅｎｕｅ \n  USD ") == "Revenue USD"
    with pytest.raises(ValueError, match="must not be empty"):
        normalize_query(" \n ")
    with pytest.raises(ValidationError, match="page_number_from"):
        RetrievalFilters(page_number_from=5, page_number_to=2)
    with pytest.raises(ValidationError, match="candidate_k"):
        RetrievalRequest(
            workspace_id=WORKSPACE_ID,
            query="revenue",
            top_k=5,
            candidate_k=2,
        )


class _FakeCrossEncoder:
    def predict(self, pairs: list[tuple[str, str]], **_: object) -> list[float]:
        assert len(pairs) == 2
        return [0.0, 2.0]


@pytest.mark.asyncio
async def test_cross_encoder_converts_logits_to_probabilities_and_validates_output() -> None:
    reranker = CrossEncoderReranker("test/cross-encoder", model=_FakeCrossEncoder())
    assert await reranker.rerank("query", ["one", "two"]) == pytest.approx(
        [0.5, 1 / (1 + math.exp(-2))]
    )

    invalid = CrossEncoderReranker(
        "test/cross-encoder",
        model=type("InvalidEncoder", (), {"predict": lambda *_args, **_kwargs: [float("nan")]})(),
    )
    with pytest.raises(RerankerError, match="non-finite"):
        await invalid.rerank("query", ["text"])


@pytest.mark.asyncio
async def test_qdrant_search_scopes_workspace_and_applies_metadata_filters() -> None:
    workspace_id = uuid4()
    document_id = uuid4()
    source_table_id = uuid4()
    chunk_id = uuid4()
    observed: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "result": {"config": {"params": {"vectors": {"size": 2, "distance": "Cosine"}}}}
                },
            )
        observed.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={"result": {"points": [{"id": str(chunk_id), "score": 0.8}]}},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    index = QdrantVectorIndex(
        url="http://localhost:6333",
        collection_prefix="test",
        client=client,
    )
    space = EmbeddingSpace(provider="test", model="model", dimension=2)
    try:
        hits = await index.search(
            space,
            [0.5, 0.5],
            workspace_id=workspace_id,
            filters=RetrievalFilters(
                document_ids=[document_id],
                source_table_ids=[source_table_id],
                page_number_from=2,
                page_number_to=7,
                source_types=["table"],
                sections=["Income Statement"],
            ),
            limit=10,
        )
    finally:
        await index.aclose()
        await client.aclose()

    assert hits == [VectorSearchHit(chunk_id=chunk_id, score=0.8)]
    assert observed["limit"] == 10
    assert observed["query"] == [0.5, 0.5]
    assert observed["filter"] == {
        "must": [
            {"key": "workspace_id", "match": {"value": str(workspace_id)}},
            {"key": "document_id", "match": {"any": [str(document_id)]}},
            {"key": "source_table_id", "match": {"any": [str(source_table_id)]}},
            {"key": "source_type", "match": {"any": ["table"]}},
            {"key": "section", "match": {"any": ["Income Statement"]}},
            {"key": "page_number", "range": {"gte": 2, "lte": 7}},
        ]
    }


@pytest.mark.asyncio
async def test_benchmark_computes_recall_mrr_and_separate_latencies() -> None:
    first_id, second_id, missed_id = uuid4(), uuid4(), uuid4()
    sample = RetrievalBenchmarkSample(
        query="revenue",
        relevant_chunk_ids=frozenset({first_id, second_id}),
        workspace_id=WORKSPACE_ID,
    )

    async def retrieve(
        _: RetrievalBenchmarkSample,
        mode: RetrievalMode,
        rerank: bool,
        top_k: int,
    ) -> RetrievalResponse:
        assert top_k == 10
        ids = [first_id, missed_id, second_id] if mode == "bm25" else [missed_id, second_id]
        evidence = [
            RetrievedEvidence(
                rank=index,
                text="financial evidence",
                citation=EvidenceCitation(
                    document_id=uuid4(),
                    document_version_id=uuid4(),
                    chunk_id=chunk_id,
                    page_number=index,
                    source_type="page_text",
                    filename="report.pdf",
                    content_hash="c" * 64,
                ),
                relevance_score=0.8,
            )
            for index, chunk_id in enumerate(ids, start=1)
        ]
        return RetrievalResponse(
            status="evidence_found",
            message="Retrieved evidence.",
            evidence=evidence,
            context="financial evidence",
            diagnostics=_diagnostics(mode, rerank),
        )

    results = await evaluate_retrieval([sample], retrieve)
    assert [result.configuration for result in results] == [
        "bm25",
        "dense",
        "hybrid",
        "hybrid_with_reranking",
    ]
    assert results[0].recall_at_1 == 0.5
    assert results[0].recall_at_3 == 1
    assert results[0].mean_reciprocal_rank == 1
    assert results[0].retrieval_latency_ms == 90
    assert results[0].reranking_latency_ms == 0
    assert results[3].recall_at_1 == 0
    assert results[3].recall_at_3 == 0.5
    assert results[3].mean_reciprocal_rank == 0.5
    assert results[3].retrieval_latency_ms == 90
    assert results[3].reranking_latency_ms == 10


def _diagnostics(mode: RetrievalMode, rerank: bool) -> RetrievalDiagnostics:
    return RetrievalDiagnostics(
        mode=mode,
        normalized_query="revenue",
        bm25_candidate_count=3,
        dense_candidate_count=3,
        fused_candidate_count=3,
        reranked_candidate_count=3 if rerank else 0,
        corpus_load_latency_ms=2,
        query_embedding_latency_ms=3,
        bm25_latency_ms=5,
        dense_latency_ms=10,
        fusion_latency_ms=1,
        reranking_latency_ms=10 if rerank else 0,
        total_latency_ms=100 if rerank else 90,
        min_relevance=0.15,
    )
