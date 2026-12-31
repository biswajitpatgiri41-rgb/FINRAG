import json
from collections.abc import Sequence
from uuid import UUID, uuid4

import httpx
import pytest
from finrag_core.embeddings.service import EmbeddingBatchService, EmbeddingSpace
from finrag_core.ingestion.chunker import (
    ChunkingDocument,
    ChunkPage,
    ChunkTable,
    StructureAwareChunker,
)
from finrag_core.providers.embeddings import (
    EmbeddingInputType,
    EmbeddingResponse,
    LocalSentenceTransformerProvider,
    NvidiaEmbeddingProvider,
)
from finrag_core.providers.errors import (
    ProviderAuthenticationError,
    ProviderBadRequestError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderUnavailableError,
)
from finrag_core.retrieval.bm25 import BM25Document, BM25Index
from finrag_core.retrieval.schemas import RetrievalFilters
from finrag_core.retrieval.vector_search import (
    QdrantVectorIndex,
    VectorDimensionMismatchError,
    VectorIndexError,
    VectorPoint,
)
from pydantic import SecretStr

WORKSPACE_ID = UUID("de4d4ed1-e7ef-4846-8b2f-635d1bc1fc9b")
DOCUMENT_ID = UUID("3498dd77-6801-4daf-a619-ed3fdaf2386e")
VERSION_ID = UUID("b624c037-6bf7-4e16-a23e-4a13b135bdb6")
PAGE_ONE_ID = UUID("e22f584b-781f-4efb-9706-1f12a57f85be")
PAGE_TWO_ID = UUID("ac8f7752-97c4-48b6-a944-57f0895bb596")
TABLE_ID = UUID("6ac8320f-a0de-4e48-a455-35319807a3f4")


def _chunking_document(version_id: UUID = VERSION_ID) -> ChunkingDocument:
    return ChunkingDocument(
        workspace_id=WORKSPACE_ID,
        document_id=DOCUMENT_ID,
        document_version_id=version_id,
        pages=[
            ChunkPage(
                page_id=PAGE_ONE_ID,
                page_number=1,
                text="Quarterly results and audited revenue.",
                extraction_metadata={
                    "section_path": ["Financial Statements", "Income Statement"],
                    "headings": ["Income Statement"],
                    "extraction_quality": 0.9,
                },
            ),
            ChunkPage(
                page_id=PAGE_TWO_ID,
                page_number=2,
                text="Cash flow discussion follows.",
                extraction_metadata={"section_path": ["Cash Flows"]},
            ),
        ],
        tables=[
            ChunkTable(
                table_id=TABLE_ID,
                table_number=1,
                caption="Revenue (USD millions)",
                cells=[["Metric", "2025"], ["Revenue", "100"]],
                extraction_metadata={
                    "page_start": 1,
                    "page_end": 2,
                    "column_headers": ["Metric", "2025"],
                    "units_by_column": [None, "millions"],
                    "currency_code": "USD",
                    "footnotes": ["Unaudited."],
                    "numeric_values": [[None, "100"]],
                    "provenance": [
                        {
                            "page_number": 1,
                            "rows": [["Metric", "2025"], ["Revenue", "100"]],
                            "source": "pymupdf",
                            "repeated_header": False,
                        },
                        {
                            "page_number": 2,
                            "rows": [["Metric", "2025"], ["Cash flow", "25"]],
                            "source": "pymupdf",
                            "repeated_header": True,
                        },
                    ],
                    "quality_score": 0.9,
                    "validation_status": "unverified",
                },
            )
        ],
    )


def test_chunker_preserves_page_section_table_header_and_provenance() -> None:
    chunks = StructureAwareChunker(max_words=20, overlap_words=2).chunk(_chunking_document())
    page_chunks = [chunk for chunk in chunks if chunk.source_type == "page_text"]
    table_chunks = [chunk for chunk in chunks if chunk.source_type == "table"]

    assert [chunk.page_number for chunk in page_chunks] == [1, 2]
    assert page_chunks[0].section == "Financial Statements > Income Statement"
    assert table_chunks
    assert all(chunk.page_id in {PAGE_ONE_ID, PAGE_TWO_ID} for chunk in table_chunks)
    assert all(chunk.source_table_id == TABLE_ID for chunk in table_chunks)
    assert all("Metric | 2025" in chunk.text for chunk in table_chunks)
    assert all("Units:  | millions" in chunk.text for chunk in table_chunks)
    assert all(chunk.extraction_metadata["page_provenance"] for chunk in table_chunks)
    assert any("Revenue: 100" in chunk.text for chunk in table_chunks)


def test_chunk_ids_are_stable_for_retries_and_isolated_by_document_version() -> None:
    chunker = StructureAwareChunker(max_words=20, overlap_words=2)
    first = chunker.chunk(_chunking_document())
    repeated = chunker.chunk(_chunking_document())
    next_version = chunker.chunk(_chunking_document(uuid4()))

    assert [chunk.chunk_id for chunk in first] == [chunk.chunk_id for chunk in repeated]
    assert {chunk.chunk_id for chunk in first}.isdisjoint(
        {chunk.chunk_id for chunk in next_version}
    )
    assert len({chunk.chunk_index for chunk in first}) == len(first)


def test_chunker_splits_oversized_table_rows_without_losing_row_reference() -> None:
    document = ChunkingDocument(
        workspace_id=WORKSPACE_ID,
        document_id=DOCUMENT_ID,
        document_version_id=VERSION_ID,
        pages=[
            ChunkPage(
                page_id=PAGE_ONE_ID,
                page_number=1,
                text="",
            )
        ],
        tables=[
            ChunkTable(
                table_id=TABLE_ID,
                table_number=1,
                caption="Income",
                cells=[["Metric", "Value"], ["Revenue", " ".join(f"value{i}" for i in range(50))]],
                extraction_metadata={
                    "page_start": 1,
                    "page_end": 1,
                    "column_headers": ["Metric", "Value"],
                },
            )
        ],
    )

    chunks = StructureAwareChunker(max_words=12, overlap_words=1).chunk(document)
    table_chunks = [chunk for chunk in chunks if chunk.source_type == "table"]

    assert len(table_chunks) > 1
    assert all(len(chunk.text.split()) <= 12 for chunk in table_chunks)
    assert all(chunk.extraction_metadata["row_indices"] == [0] for chunk in table_chunks)
    assert all("Metric | Value" in chunk.text for chunk in table_chunks)


class _FakeSentenceTransformer:
    def __init__(self) -> None:
        self.inputs: list[str] = []

    def get_sentence_embedding_dimension(self) -> int:
        return 2

    def encode(self, texts: list[str], **_: object) -> list[list[float]]:
        self.inputs.extend(texts)
        return [[1.0, 0.0] for _ in texts]


@pytest.mark.asyncio
async def test_local_e5_embeddings_use_passage_prefix_and_report_dimension() -> None:
    model = _FakeSentenceTransformer()
    provider = LocalSentenceTransformerProvider("intfloat/e5-small-v2", model=model)

    response = await provider.embed(["revenue grew"], input_type="document")

    assert model.inputs == ["passage: revenue grew"]
    assert response.provider == "local"
    assert response.vectors == [[1.0, 0.0]]


class _FakeEmbeddingProvider:
    provider_name = "test"
    model_name = "test-model"

    def __init__(self, *, dimension: int = 2, change_dimension: bool = False) -> None:
        self.dimension = dimension
        self.change_dimension = change_dimension
        self.calls = 0

    async def embed(
        self,
        texts: Sequence[str],
        *,
        input_type: EmbeddingInputType = "document",
    ) -> EmbeddingResponse:
        self.calls += 1
        dimension = self.dimension + int(self.change_dimension and self.calls > 1)
        return EmbeddingResponse(
            provider=self.provider_name,
            model=self.model_name,
            vectors=[[1.0] * dimension for _ in texts],
            token_count=len(texts),
            latency_ms=1,
        )

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_embedding_batches_validate_dimensions_and_separate_embedding_spaces() -> None:
    service = EmbeddingBatchService(_FakeEmbeddingProvider(), batch_size=2)
    result = await service.embed_documents(["a", "b", "c"])
    assert len(result.vectors) == 3
    assert result.space.dimension == 2
    assert result.token_count == 3
    assert (
        EmbeddingSpace(provider="test", model="one", dimension=2).key
        != EmbeddingSpace(provider="test", model="two", dimension=2).key
    )

    changed = EmbeddingBatchService(
        _FakeEmbeddingProvider(change_dimension=True),
        batch_size=1,
    )
    with pytest.raises(ValueError, match="changed its model or vector dimension"):
        await changed.embed_documents(["a", "b"])


def _nvidia_provider(
    handler: httpx.MockTransport,
    *,
    retries: int = 0,
) -> NvidiaEmbeddingProvider:
    return NvidiaEmbeddingProvider(
        api_key=SecretStr("test-secret-never-returned"),
        base_url="https://api.example.test/v1",
        model_name="vendor/embedding-model",
        max_retries=retries,
        retry_base_seconds=0,
        client=httpx.AsyncClient(transport=handler),
    )


@pytest.mark.asyncio
async def test_nvidia_embeddings_validate_response_order_and_usage() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/embeddings"
        body = json.loads(request.content)
        assert body["model"] == "vendor/embedding-model"
        return httpx.Response(
            200,
            json={
                "model": "vendor/embedding-model",
                "data": [
                    {"index": 1, "embedding": [0.0, 1.0]},
                    {"index": 0, "embedding": [1.0, 0.0]},
                ],
                "usage": {"total_tokens": 7},
            },
        )

    provider = _nvidia_provider(httpx.MockTransport(handle))
    result = await provider.embed(["one", "two"])
    await provider.aclose()

    assert result.vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert result.token_count == 7


@pytest.mark.parametrize(
    ("status_code", "exception_type"),
    [
        (400, ProviderBadRequestError),
        (401, ProviderAuthenticationError),
        (429, ProviderRateLimitError),
        (503, ProviderUnavailableError),
    ],
)
@pytest.mark.asyncio
async def test_nvidia_embeddings_normalize_provider_failures(
    status_code: int,
    exception_type: type[Exception],
) -> None:
    provider = _nvidia_provider(
        httpx.MockTransport(lambda _: httpx.Response(status_code, text="private provider body"))
    )
    with pytest.raises(exception_type) as caught:
        await provider.embed(["text"])
    await provider.aclose()

    assert "private provider body" not in str(caught.value)
    assert "test-secret-never-returned" not in str(caught.value)


@pytest.mark.asyncio
async def test_nvidia_embeddings_retry_budget_and_invalid_output() -> None:
    attempts = 0

    def unavailable(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(503)

    provider = _nvidia_provider(httpx.MockTransport(unavailable), retries=2)
    with pytest.raises(ProviderUnavailableError):
        await provider.embed(["text"])
    await provider.aclose()
    assert attempts == 3

    invalid = _nvidia_provider(
        httpx.MockTransport(lambda _: httpx.Response(200, json={"data": []}))
    )
    with pytest.raises(ProviderResponseError):
        await invalid.embed(["text"])
    await invalid.aclose()


def _point(
    *,
    workspace_id: UUID = WORKSPACE_ID,
    document_id: UUID = DOCUMENT_ID,
    model: str = "test-model",
) -> VectorPoint:
    return VectorPoint(
        chunk_id=uuid4(),
        workspace_id=workspace_id,
        document_id=document_id,
        document_version_id=VERSION_ID,
        page_id=PAGE_ONE_ID,
        page_number=1,
        source_table_id=TABLE_ID,
        section="Income Statement",
        content_hash="a" * 64,
        source_type="table",
        extraction_metadata={"table_id": str(TABLE_ID)},
        embedding_provider="test",
        embedding_model=model,
        indexing_version="1",
        text="Revenue: 100",
        vector=[1.0, 0.0],
    )


def _qdrant_transport() -> tuple[httpx.MockTransport, dict[str, object]]:
    state: dict[str, object] = {"collections": {}, "points": {}}

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        collections = state["collections"]
        points = state["points"]
        assert isinstance(collections, dict)
        assert isinstance(points, dict)
        if path == "/collections" and request.method == "GET":
            return httpx.Response(
                200,
                json={"result": {"collections": [{"name": name} for name in collections]}},
            )
        if path.startswith("/collections/"):
            parts = path.split("/")
            collection_name = parts[2]
            if len(parts) == 3:
                if request.method == "GET":
                    if collection_name not in collections:
                        return httpx.Response(404)
                    return httpx.Response(
                        200,
                        json={
                            "result": {
                                "config": {
                                    "params": {
                                        "vectors": {
                                            "size": collections[collection_name],
                                            "distance": "Cosine",
                                        }
                                    }
                                }
                            }
                        },
                    )
                if request.method == "PUT":
                    body = json.loads(request.content)
                    collections[collection_name] = body["vectors"]["size"]
                    points[collection_name] = {}
                    return httpx.Response(200, json={"result": True})
            if len(parts) == 4 and parts[3] == "points" and request.method == "PUT":
                body = json.loads(request.content)
                bucket = points.setdefault(collection_name, {})
                for point in body["points"]:
                    bucket[point["id"]] = point
                return httpx.Response(200, json={"result": {"status": "completed"}})
            if len(parts) == 5 and parts[3:5] == ["points", "delete"]:
                body = json.loads(request.content)
                must = body["filter"]["must"]
                bucket = points.get(collection_name, {})
                for identifier, point in list(bucket.items()):
                    payload = point["payload"]
                    if all(
                        payload.get(condition["key"]) == condition["match"]["value"]
                        for condition in must
                    ):
                        del bucket[identifier]
                return httpx.Response(200, json={"result": {"status": "completed"}})
        return httpx.Response(404)

    return httpx.MockTransport(handle), state


@pytest.mark.asyncio
async def test_qdrant_upserts_idempotently_separates_models_and_deletes_by_workspace() -> None:
    transport, state = _qdrant_transport()
    client = httpx.AsyncClient(transport=transport)
    index = QdrantVectorIndex(url="http://localhost:6333", client=client)
    first_space = EmbeddingSpace(provider="test", model="model-a", dimension=2)
    second_space = EmbeddingSpace(provider="test", model="model-b", dimension=2)
    other_workspace = uuid4()
    point = _point(model="model-a")
    other_point = _point(workspace_id=other_workspace, model="model-a")

    await index.upsert(first_space, [point])
    await index.upsert(first_space, [point])
    await index.upsert(second_space, [_point(model="model-b")])
    await index.upsert(first_space, [other_point])
    await index.delete_document(workspace_id=WORKSPACE_ID, document_id=DOCUMENT_ID)

    collections = state["collections"]
    points = state["points"]
    assert isinstance(collections, dict)
    assert isinstance(points, dict)
    assert len(collections) == 2
    assert len(points[index.collection_name(first_space)]) == 1
    assert len(points[index.collection_name(second_space)]) == 0
    remaining = next(iter(points[index.collection_name(first_space)].values()))
    assert remaining["payload"]["workspace_id"] == str(other_workspace)
    assert remaining["payload"]["chunk_id"] == str(other_point.chunk_id)
    await index.aclose()


@pytest.mark.asyncio
async def test_qdrant_splits_large_upserts_into_bounded_batches() -> None:
    batch_sizes: list[int] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/points") and request.method == "PUT":
            batch_sizes.append(len(json.loads(request.content)["points"]))
            return httpx.Response(200, json={"result": {"status": "completed"}})
        if request.url.path.startswith("/collections/"):
            if request.method == "GET":
                return httpx.Response(404)
            return httpx.Response(200, json={"result": True})
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    index = QdrantVectorIndex(url="http://localhost:6333", client=client)
    try:
        await index.upsert(
            EmbeddingSpace(provider="test", model="test-model", dimension=2),
            [_point() for _ in range(129)],
        )
    finally:
        await index.aclose()
        await client.aclose()

    assert batch_sizes == [128, 1]


@pytest.mark.asyncio
async def test_qdrant_health_check_retries_transient_outage() -> None:
    request_count = 0

    def handle(_: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        if request_count == 1:
            return httpx.Response(503, headers={"Retry-After": "0"})
        return httpx.Response(200, text="healthz check passed")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    index = QdrantVectorIndex(
        url="http://localhost:6333",
        max_retries=1,
        client=client,
    )
    try:
        await index.check_connection()
    finally:
        await index.aclose()
        await client.aclose()

    assert request_count == 2


@pytest.mark.asyncio
async def test_qdrant_health_check_reports_persistent_outage() -> None:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(503, text="unavailable"))
    )
    index = QdrantVectorIndex(
        url="http://localhost:6333",
        max_retries=0,
        client=client,
    )
    try:
        with pytest.raises(VectorIndexError, match="health check failed"):
            await index.check_connection()
    finally:
        await index.aclose()
        await client.aclose()


@pytest.mark.asyncio
async def test_qdrant_rejects_existing_collection_dimension_mismatch() -> None:
    transport, state = _qdrant_transport()
    client = httpx.AsyncClient(transport=transport)
    index = QdrantVectorIndex(url="http://localhost:6333", client=client)
    space = EmbeddingSpace(provider="test", model="model", dimension=2)
    collections = state["collections"]
    assert isinstance(collections, dict)
    collections[index.collection_name(space)] = 3

    with pytest.raises(VectorDimensionMismatchError, match="expected 2"):
        await index.ensure_collection(space)
    await index.aclose()


@pytest.mark.asyncio
async def test_qdrant_search_does_not_create_missing_collection() -> None:
    requests: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request.method)
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    index = QdrantVectorIndex(url="http://localhost:6333", client=client)
    try:
        with pytest.raises(VectorIndexError, match="complete document indexing"):
            await index.search(
                EmbeddingSpace(provider="test", model="missing", dimension=2),
                [0.5, 0.5],
                workspace_id=WORKSPACE_ID,
                filters=RetrievalFilters(),
                limit=5,
            )
    finally:
        await index.aclose()
        await client.aclose()

    assert requests == ["GET"]


def test_qdrant_requires_tls_for_api_keys_on_remote_hosts() -> None:
    with pytest.raises(ValueError, match="requires HTTPS"):
        QdrantVectorIndex(
            url="http://qdrant.internal:6333",
            api_key=SecretStr("test-qdrant-secret"),
        )


def test_bm25_rejects_cross_workspace_chunks_and_ranks_financial_terms() -> None:
    target = BM25Document(
        workspace_id=WORKSPACE_ID,
        chunk_id=uuid4(),
        document_id=DOCUMENT_ID,
        document_version_id=VERSION_ID,
        page_number=1,
        section="Income Statement",
        source_type="table",
        text="Revenue was 100 USD million in FY2025.",
        metadata={"content_hash": "a" * 64},
    )
    other = BM25Document(
        workspace_id=uuid4(),
        chunk_id=uuid4(),
        document_id=uuid4(),
        document_version_id=uuid4(),
        page_number=1,
        section=None,
        source_type="page_text",
        text="Unrelated topic.",
        metadata={},
    )
    index = BM25Index(workspace_id=WORKSPACE_ID, documents=[target])

    assert index.search("FY2025 revenue", limit=1)[0].document.chunk_id == target.chunk_id
    with pytest.raises(ValueError, match="another workspace"):
        BM25Index(workspace_id=WORKSPACE_ID, documents=[target, other])


def test_bm25_reuses_persisted_tokens_for_chunk_indexing() -> None:
    document = BM25Document(
        workspace_id=WORKSPACE_ID,
        chunk_id=uuid4(),
        document_id=DOCUMENT_ID,
        document_version_id=VERSION_ID,
        page_number=1,
        section=None,
        source_type="page_text",
        text="stored chunk text",
        metadata={"bm25_tokens": ["annual", "revenue", "fy2025"]},
    )
    index = BM25Index(workspace_id=WORKSPACE_ID, documents=[document])

    assert index.search("FY2025", limit=1)[0].document.chunk_id == document.chunk_id
