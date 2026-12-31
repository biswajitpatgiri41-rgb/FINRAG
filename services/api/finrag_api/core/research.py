"""API-lifetime composition for the shared FINRAG research services."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from finrag_core.agents.graph import ResearchOrchestrator
from finrag_core.agents.tools import (
    ResearchExecutionContext,
    ResearchToolRegistry,
    build_research_tool_handlers,
)
from finrag_core.embeddings.service import EmbeddingBatchService
from finrag_core.evaluation.cost_tracking import PricingCatalog
from finrag_core.financial.research import load_financial_observations
from finrag_core.providers.embeddings import (
    EmbeddingProvider,
    LocalSentenceTransformerProvider,
    NvidiaEmbeddingProvider,
)
from finrag_core.providers.errors import ProviderNotFoundError
from finrag_core.providers.registry import ModelGateway, ProviderRegistry
from finrag_core.retrieval.reranking import CrossEncoderReranker
from finrag_core.retrieval.service import RetrievalService
from finrag_core.retrieval.vector_search import QdrantVectorIndex
from finrag_core.schemas.financial import NormalizedFinancialObservation

from finrag_api.core.config import Settings


@dataclass
class ResearchRuntime:
    orchestrator: ResearchOrchestrator
    tool_registry: ResearchToolRegistry
    embedding_provider: EmbeddingProvider
    vector_index: QdrantVectorIndex

    async def aclose(self) -> None:
        try:
            await self.vector_index.aclose()
        finally:
            await self.embedding_provider.aclose()


async def create_research_runtime(
    settings: Settings,
    provider_registry: ProviderRegistry,
    pricing_catalog: PricingCatalog,
) -> ResearchRuntime | None:
    """Return no research runtime until chat, embedding, and vector services are configured."""
    if settings.qdrant_url is None or settings.finrag_embedding_model is None:
        return None
    try:
        provider_registry.get("nvidia")
    except ProviderNotFoundError:
        return None

    if settings.finrag_embedding_provider == "nvidia":
        if settings.nvidia_embedding_api_key is None or settings.nvidia_embedding_model is None:
            return None
        embedding_provider: EmbeddingProvider = NvidiaEmbeddingProvider(
            api_key=settings.nvidia_embedding_api_key,
            base_url=settings.nvidia_base_url,
            model_name=settings.nvidia_embedding_model,
            timeout_seconds=settings.nvidia_timeout_seconds,
            max_retries=settings.nvidia_max_retries,
        )
    else:
        embedding_provider = LocalSentenceTransformerProvider(
            settings.finrag_embedding_model,
            batch_size=settings.finrag_embedding_batch_size,
            device=settings.finrag_embedding_device,
        )

    vector_index: QdrantVectorIndex | None = None
    try:
        vector_index = QdrantVectorIndex(
            url=settings.qdrant_url,
            collection_prefix=settings.qdrant_collection,
            api_key=settings.qdrant_api_key,
            timeout_seconds=settings.qdrant_timeout_seconds,
            max_retries=settings.qdrant_max_retries,
        )
        retrieval = RetrievalService(
            EmbeddingBatchService(
                embedding_provider,
                batch_size=settings.finrag_embedding_batch_size,
            ),
            vector_index,
            reranker=(
                CrossEncoderReranker(settings.finrag_reranker_model)
                if settings.finrag_reranker_model is not None
                else None
            ),
        )

        async def observation_loader(
            context: ResearchExecutionContext,
            observation_ids: list[UUID],
        ) -> list[NormalizedFinancialObservation]:
            return await load_financial_observations(
                context.session,
                workspace_id=context.workspace_id,
                observation_ids=observation_ids,
            )

        gateway = ModelGateway(provider_registry, default_provider="nvidia")
        tools = ResearchToolRegistry(build_research_tool_handlers(retrieval, observation_loader))
        orchestrator = ResearchOrchestrator(
            gateway,
            tools,
            pricing_catalog=pricing_catalog,
        )
    except Exception:
        if vector_index is not None:
            await vector_index.aclose()
        await embedding_provider.aclose()
        raise
    return ResearchRuntime(
        orchestrator=orchestrator,
        tool_registry=tools,
        embedding_provider=embedding_provider,
        vector_index=vector_index,
    )
