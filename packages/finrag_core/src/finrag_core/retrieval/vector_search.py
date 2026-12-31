"""Qdrant REST index with one collection per embedding space."""

import asyncio
import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from finrag_core.embeddings.service import EmbeddingSpace
from finrag_core.retrieval.schemas import RetrievalFilters


class VectorIndexError(RuntimeError):
    pass


class VectorDimensionMismatchError(VectorIndexError):
    pass


@dataclass(frozen=True)
class VectorSearchHit:
    chunk_id: UUID
    score: float


class VectorPoint(BaseModel):
    chunk_id: UUID
    workspace_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_id: UUID | None
    page_number: int = Field(ge=1)
    source_table_id: UUID | None
    section: str | None
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_type: str
    extraction_metadata: dict[str, object]
    embedding_provider: str = Field(min_length=1)
    embedding_model: str = Field(min_length=1)
    indexing_version: str = Field(min_length=1)
    text: str = Field(min_length=1)
    vector: list[float] = Field(min_length=1)

    model_config = ConfigDict(frozen=True, extra="forbid")


class VectorIndex(Protocol):
    async def upsert(self, space: EmbeddingSpace, points: Sequence[VectorPoint]) -> None:
        """Idempotently upsert points into the selected embedding-space collection."""

    async def delete_document_version(
        self,
        space: EmbeddingSpace,
        *,
        workspace_id: UUID,
        document_id: UUID,
        document_version_id: UUID,
    ) -> None:
        """Remove one workspace-scoped document version from the selected space."""

    async def delete_document(self, *, workspace_id: UUID, document_id: UUID) -> None:
        """Remove a workspace-scoped document from every managed embedding space."""


class QdrantVectorIndex:
    MAX_UPSERT_BATCH_POINTS = 128

    def __init__(
        self,
        *,
        url: str,
        collection_prefix: str = "finrag_chunks",
        api_key: SecretStr | None = None,
        timeout_seconds: float = 10,
        max_retries: int = 2,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("QDRANT_URL must be an HTTP(S) URL without user info or query")
        is_local = parsed.hostname.casefold() in {"localhost", "127.0.0.1", "::1"}
        if parsed.scheme != "https" and not is_local:
            raise ValueError("QDRANT_URL requires HTTPS for non-local hosts")
        if api_key is not None and not api_key.get_secret_value().strip():
            raise ValueError("QDRANT_API_KEY must not be empty")
        if not collection_prefix or len(collection_prefix) > 40:
            raise ValueError("collection_prefix must contain 1-40 characters")
        if any(not (char.isalnum() or char in "_-") for char in collection_prefix):
            raise ValueError("collection_prefix may contain only letters, numbers, '_' or '-'")
        if timeout_seconds <= 0 or timeout_seconds > 300 or not 0 <= max_retries <= 5:
            raise ValueError("Qdrant timeout and retry count exceed their supported bounds")
        self._base_url = url.rstrip("/")
        self.collection_prefix = collection_prefix
        self._api_key = api_key
        self._max_retries = max_retries
        self._owns_client = client is None
        headers = {"api-key": api_key.get_secret_value()} if api_key is not None else {}
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            headers=headers,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def check_connection(self) -> None:
        try:
            await self._request("GET", "/healthz")
        except VectorIndexError as exc:
            raise VectorIndexError("Qdrant health check failed") from exc

    def collection_name(self, space: EmbeddingSpace) -> str:
        return f"{self.collection_prefix}_{space.key}"

    async def ensure_collection(self, space: EmbeddingSpace) -> str:
        name = self.collection_name(space)
        response = await self._request(
            "GET",
            f"/collections/{quote(name, safe='')}",
            allow_not_found=True,
        )
        if response.status_code == 404:
            created = await self._request(
                "PUT",
                f"/collections/{quote(name, safe='')}",
                json={
                    "vectors": {
                        "size": space.dimension,
                        "distance": "Cosine",
                    }
                },
                allow_conflict=True,
            )
            if created.status_code == 409:
                response = await self._request(
                    "GET",
                    f"/collections/{quote(name, safe='')}",
                )
            else:
                return name
        self._validate_collection_response(name, response, space)
        return name

    async def _existing_collection(self, space: EmbeddingSpace) -> str:
        name = self.collection_name(space)
        response = await self._request(
            "GET",
            f"/collections/{quote(name, safe='')}",
            allow_not_found=True,
        )
        if response.status_code == 404:
            raise VectorIndexError(
                "Embedding-space collection does not exist; complete document indexing first"
            )
        self._validate_collection_response(name, response, space)
        return name

    def _validate_collection_response(
        self,
        name: str,
        response: httpx.Response,
        space: EmbeddingSpace,
    ) -> None:
        try:
            body = response.json()
            vectors = body["result"]["config"]["params"]["vectors"]
            dimension = self._vector_dimension(vectors)
        except (ValueError, TypeError, KeyError) as exc:
            raise VectorIndexError("Qdrant returned an invalid collection configuration") from exc
        if dimension != space.dimension:
            raise VectorDimensionMismatchError(
                f"Collection {name} has dimension {dimension}, expected {space.dimension}; "
                "use a new embedding-space collection and re-index"
            )

    async def upsert(
        self,
        space: EmbeddingSpace,
        points: Sequence[VectorPoint],
    ) -> None:
        if not points:
            return
        for point in points:
            if len(point.vector) != space.dimension:
                raise VectorDimensionMismatchError(
                    f"Chunk {point.chunk_id} has dimension {len(point.vector)}, "
                    f"expected {space.dimension}"
                )
            if any(not math.isfinite(value) for value in point.vector):
                raise VectorIndexError(f"Chunk {point.chunk_id} has a non-finite vector")
            if point.embedding_model != space.model:
                raise VectorIndexError("Point model does not match the selected embedding space")
            if point.embedding_provider != space.provider:
                raise VectorIndexError("Point provider does not match the selected embedding space")
        name = await self.ensure_collection(space)
        for offset in range(0, len(points), self.MAX_UPSERT_BATCH_POINTS):
            batch = points[offset : offset + self.MAX_UPSERT_BATCH_POINTS]
            await self._request(
                "PUT",
                f"/collections/{quote(name, safe='')}/points",
                params={"wait": "true"},
                json={
                    "points": [
                        {
                            "id": str(point.chunk_id),
                            "vector": point.vector,
                            "payload": point.model_dump(
                                mode="json",
                                exclude={"vector"},
                            ),
                        }
                        for point in batch
                    ]
                },
            )

    async def search(
        self,
        space: EmbeddingSpace,
        query_vector: Sequence[float],
        *,
        workspace_id: UUID,
        filters: RetrievalFilters,
        limit: int,
    ) -> list[VectorSearchHit]:
        if len(query_vector) != space.dimension:
            raise VectorDimensionMismatchError(
                f"Query vector has dimension {len(query_vector)}, expected {space.dimension}"
            )
        if any(not math.isfinite(value) for value in query_vector):
            raise VectorIndexError("Query vector contains a non-finite value")
        if not 1 <= limit <= 200:
            raise ValueError("limit must be between 1 and 200")
        name = await self._existing_collection(space)
        response = await self._request(
            "POST",
            f"/collections/{quote(name, safe='')}/points/query",
            json={
                "query": list(query_vector),
                "filter": self._search_filter(workspace_id, filters),
                "limit": limit,
                "with_payload": False,
                "with_vector": False,
            },
        )
        try:
            points = response.json()["result"]["points"]
            if not isinstance(points, list):
                raise TypeError("Qdrant query result is not a list")
            hits: list[VectorSearchHit] = []
            for point in points:
                if not isinstance(point, dict):
                    raise TypeError("Qdrant returned an invalid point")
                chunk_id = UUID(str(point["id"]))
                score = float(point["score"])
                if not math.isfinite(score):
                    raise ValueError("Qdrant returned a non-finite score")
                hits.append(VectorSearchHit(chunk_id=chunk_id, score=score))
            return hits
        except (ValueError, TypeError, KeyError) as exc:
            raise VectorIndexError("Qdrant returned an invalid vector search response") from exc

    async def delete_document_version(
        self,
        space: EmbeddingSpace,
        *,
        workspace_id: UUID,
        document_id: UUID,
        document_version_id: UUID,
    ) -> None:
        name = await self.ensure_collection(space)
        await self._delete_filter(
            name,
            {
                "must": [
                    self._match("workspace_id", workspace_id),
                    self._match("document_id", document_id),
                    self._match("document_version_id", document_version_id),
                ]
            },
        )

    async def delete_document(
        self,
        *,
        workspace_id: UUID,
        document_id: UUID,
    ) -> None:
        response = await self._request("GET", "/collections")
        try:
            collections = response.json()["result"]["collections"]
            names = [
                item["name"]
                for item in collections
                if isinstance(item, dict)
                and isinstance(item.get("name"), str)
                and item["name"].startswith(f"{self.collection_prefix}_")
            ]
        except (ValueError, TypeError, KeyError) as exc:
            raise VectorIndexError("Qdrant returned an invalid collection listing") from exc
        filter_json: dict[str, object] = {
            "must": [
                self._match("workspace_id", workspace_id),
                self._match("document_id", document_id),
            ]
        }
        for name in names:
            await self._delete_filter(name, filter_json)

    async def _delete_filter(self, collection_name: str, filter_json: dict[str, object]) -> None:
        await self._request(
            "POST",
            f"/collections/{quote(collection_name, safe='')}/points/delete",
            params={"wait": "true"},
            json={"filter": filter_json},
        )

    @staticmethod
    def _match(key: str, value: UUID) -> dict[str, object]:
        return {"key": key, "match": {"value": str(value)}}

    @staticmethod
    def _search_filter(workspace_id: UUID, filters: RetrievalFilters) -> dict[str, object]:
        must: list[dict[str, object]] = [
            {"key": "workspace_id", "match": {"value": str(workspace_id)}}
        ]
        for key, identifiers in (
            ("document_id", filters.document_ids),
            ("document_version_id", filters.document_version_ids),
            ("source_table_id", filters.source_table_ids),
            ("source_type", filters.source_types),
            ("section", filters.sections),
        ):
            if identifiers:
                must.append({"key": key, "match": {"any": [str(item) for item in identifiers]}})
        page_range: dict[str, int] = {}
        if filters.page_number_from is not None:
            page_range["gte"] = filters.page_number_from
        if filters.page_number_to is not None:
            page_range["lte"] = filters.page_number_to
        if page_range:
            must.append({"key": "page_number", "range": page_range})
        return {"must": must}

    @staticmethod
    def _vector_dimension(vectors: object) -> int:
        value: object
        if isinstance(vectors, Mapping):
            value = vectors.get("size")
        else:
            value = getattr(vectors, "size", None)
        if not isinstance(value, int) or value < 1:
            raise ValueError("Collection vector configuration has no valid dimension")
        return value

    async def _request(
        self,
        method: str,
        path: str,
        *,
        allow_not_found: bool = False,
        allow_conflict: bool = False,
        params: Mapping[str, str] | None = None,
        json: dict[str, object] | None = None,
    ) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._client.request(
                    method,
                    f"{self._base_url}{path}",
                    headers=(
                        {"api-key": self._api_key.get_secret_value()}
                        if self._api_key is not None
                        else None
                    ),
                    params=params,
                    json=json,
                )
            except httpx.RequestError as exc:
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_delay(attempt))
                    continue
                message = (
                    "Qdrant request timed out"
                    if isinstance(exc, httpx.TimeoutException)
                    else "Unable to connect to Qdrant"
                )
                raise VectorIndexError(message) from exc
            if (allow_not_found and response.status_code == 404) or (
                allow_conflict and response.status_code == 409
            ):
                return response
            if response.status_code in {408, 425, 429, 500, 502, 503, 504} and attempt < (
                self._max_retries
            ):
                await asyncio.sleep(self._retry_delay(attempt, response))
                continue
            if response.is_error:
                raise VectorIndexError(f"Qdrant returned HTTP {response.status_code}")
            return response
        raise VectorIndexError("Qdrant request exhausted its retry budget")

    @staticmethod
    def _retry_delay(attempt: int, response: httpx.Response | None = None) -> float:
        retry_after = response.headers.get("Retry-After") if response is not None else None
        if retry_after is not None:
            try:
                delay = min(max(float(retry_after), 0), 30)
            except ValueError:
                delay = 0.25 * (2**attempt)
        else:
            delay = 0.25 * (2**attempt)
        return delay * random.uniform(0.8, 1.2)
