"""Batch validation and embedding-space identity management."""

import hashlib
import math
from collections.abc import AsyncIterator, Sequence

from pydantic import BaseModel, ConfigDict, Field

from finrag_core.providers.embeddings import EmbeddingInputType, EmbeddingProvider


class EmbeddingSpace(BaseModel):
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    dimension: int = Field(gt=0)

    model_config = ConfigDict(frozen=True, extra="forbid")

    @property
    def key(self) -> str:
        identity = f"{self.provider.casefold()}\0{self.model}\0{self.dimension}"
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]


class EmbeddedBatch(BaseModel):
    vectors: list[list[float]] = Field(min_length=1)
    space: EmbeddingSpace
    token_count: int | None = Field(default=None, ge=0)
    latency_ms: float = Field(ge=0)

    model_config = ConfigDict(extra="forbid")


class EmbeddingBatchService:
    def __init__(self, provider: EmbeddingProvider, *, batch_size: int = 64) -> None:
        if not 1 <= batch_size <= 1024:
            raise ValueError("batch_size must be between 1 and 1024")
        self.provider = provider
        self.batch_size = batch_size
        self._space: EmbeddingSpace | None = None

    @property
    def space(self) -> EmbeddingSpace | None:
        return self._space

    async def embed_query(self, text: str) -> EmbeddedBatch:
        if not text.strip():
            raise ValueError("query text must not be empty")
        return await self.embed_documents([text], input_type="query")

    async def embed_documents(
        self,
        texts: Sequence[str],
        *,
        input_type: EmbeddingInputType = "document",
    ) -> EmbeddedBatch:
        vectors: list[list[float]] = []
        token_count = 0
        has_token_count = False
        latency_ms = 0.0
        space: EmbeddingSpace | None = None
        async for batch in self.iter_embed_documents(texts, input_type=input_type):
            vectors.extend(batch.vectors)
            space = batch.space
            latency_ms += batch.latency_ms
            if batch.token_count is not None:
                token_count += batch.token_count
                has_token_count = True
        if space is None:
            raise ValueError("Embedding provider returned no embedding space")
        return EmbeddedBatch(
            vectors=vectors,
            space=space,
            token_count=token_count if has_token_count else None,
            latency_ms=latency_ms,
        )

    async def iter_embed_documents(
        self,
        texts: Sequence[str],
        *,
        input_type: EmbeddingInputType = "document",
    ) -> AsyncIterator[EmbeddedBatch]:
        if not texts:
            raise ValueError("At least one document text is required")
        discovered_space: EmbeddingSpace | None = None

        for offset in range(0, len(texts), self.batch_size):
            batch = texts[offset : offset + self.batch_size]
            response = await self.provider.embed(batch, input_type=input_type)
            if len(response.vectors) != len(batch):
                raise ValueError("Embedding provider returned a different number of vectors")
            batch_dimension: int | None = None
            for vector in response.vectors:
                if not vector or any(not math.isfinite(value) for value in vector):
                    raise ValueError("Embedding provider returned an empty or non-finite vector")
                if batch_dimension is None:
                    batch_dimension = len(vector)
                elif len(vector) != batch_dimension:
                    raise ValueError("Embedding provider returned inconsistent vector dimensions")
            if batch_dimension is None:
                raise ValueError("Embedding provider returned no vectors")
            current_space = EmbeddingSpace(
                provider=response.provider,
                model=response.model,
                dimension=batch_dimension,
            )
            if discovered_space is not None and current_space != discovered_space:
                raise ValueError(
                    "Embedding provider changed its model or vector dimension mid-batch"
                )
            if self._space is not None and current_space != self._space:
                raise ValueError(
                    "Embedding space changed; configure a new collection and re-index documents"
                )
            discovered_space = current_space
            self._space = discovered_space
            yield EmbeddedBatch(
                vectors=response.vectors,
                space=discovered_space,
                token_count=response.token_count,
                latency_ms=response.latency_ms,
            )
