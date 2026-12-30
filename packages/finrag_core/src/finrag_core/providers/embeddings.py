"""Provider-independent embedding contracts and adapters."""

import asyncio
import importlib
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Literal, Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from .errors import (
    ProviderAuthenticationError,
    ProviderBadRequestError,
    ProviderConfigurationError,
    ProviderConnectionError,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

EmbeddingInputType = Literal["document", "query"]


class EmbeddingResponse(BaseModel):
    provider: str
    model: str
    vectors: list[list[float]] = Field(min_length=1)
    token_count: int | None = Field(default=None, ge=0)
    latency_ms: float = Field(ge=0)

    model_config = ConfigDict(extra="forbid")


class EmbeddingProvider(Protocol):
    provider_name: str
    model_name: str

    async def embed(
        self,
        texts: Sequence[str],
        *,
        input_type: EmbeddingInputType = "document",
    ) -> EmbeddingResponse:
        """Create embeddings for a non-empty sequence of text inputs."""

    async def aclose(self) -> None:
        """Release provider-owned resources."""


class LocalSentenceTransformerProvider:
    provider_name = "local"

    def __init__(
        self,
        model_name: str,
        *,
        batch_size: int = 32,
        device: str | None = None,
        model: object | None = None,
    ) -> None:
        if not model_name.strip():
            raise ValueError("model_name must not be empty")
        if not 1 <= batch_size <= 1024:
            raise ValueError("batch_size must be between 1 and 1024")
        self.model_name = model_name.strip()
        self.batch_size = batch_size
        self.device = device
        self._model = model
        self._load_lock = asyncio.Lock()
        self.embedding_dimension: int | None = self._model_dimension(model)

    async def aclose(self) -> None:
        return None

    async def embed(
        self,
        texts: Sequence[str],
        *,
        input_type: EmbeddingInputType = "document",
    ) -> EmbeddingResponse:
        inputs = self._validate_texts(texts)
        model = await self._load_model()
        prepared = [self._prepare_input(text, input_type) for text in inputs]
        started = time.perf_counter()
        try:
            vectors = await asyncio.to_thread(self._encode, model, prepared)
        except ProviderError:
            raise
        except (RuntimeError, ValueError, TypeError) as exc:
            raise ProviderResponseError(
                "Local embedding model returned an invalid response",
                provider=self.provider_name,
                model=self.model_name,
            ) from exc
        return EmbeddingResponse(
            provider=self.provider_name,
            model=self.model_name,
            vectors=vectors,
            latency_ms=(time.perf_counter() - started) * 1000,
        )

    async def _load_model(self) -> object:
        if self._model is not None:
            return self._model
        async with self._load_lock:
            if self._model is not None:
                return self._model
            try:
                module = importlib.import_module("sentence_transformers")
            except ImportError as exc:
                raise ProviderConfigurationError(
                    "Install the worker indexing extra to use local sentence-transformer models",
                    provider=self.provider_name,
                    model=self.model_name,
                ) from exc
            try:
                self._model = await asyncio.to_thread(
                    module.__dict__["SentenceTransformer"],
                    self.model_name,
                    device=self.device,
                )
            except (KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
                raise ProviderConfigurationError(
                    "Unable to load the configured local embedding model",
                    provider=self.provider_name,
                    model=self.model_name,
                ) from exc
            self.embedding_dimension = self._model_dimension(self._model)
            if self.embedding_dimension is None or self.embedding_dimension < 1:
                raise ProviderConfigurationError(
                    "Local embedding model does not report a valid vector dimension",
                    provider=self.provider_name,
                    model=self.model_name,
                )
            return self._model

    def _encode(self, model: object, texts: list[str]) -> list[list[float]]:
        encode = getattr(model, "encode", None)
        if not callable(encode):
            raise ProviderResponseError(
                "Configured local model does not provide an encoder",
                provider=self.provider_name,
                model=self.model_name,
            )
        raw = encode(
            texts,
            batch_size=self.batch_size,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        if hasattr(raw, "tolist"):
            raw = raw.tolist()
        if not isinstance(raw, list):
            raise TypeError("Embedding model output is not a list")
        return [[float(value) for value in vector] for vector in raw]

    def _prepare_input(self, text: str, input_type: EmbeddingInputType) -> str:
        model_family = self.model_name.rsplit("/", 1)[-1].casefold()
        if model_family.startswith("e5"):
            prefix = "query: " if input_type == "query" else "passage: "
            return prefix + text
        return text

    @staticmethod
    def _model_dimension(model: object | None) -> int | None:
        if model is None:
            return None
        getter = getattr(model, "get_sentence_embedding_dimension", None)
        value = getter() if callable(getter) else None
        return value if isinstance(value, int) else None

    def _validate_texts(self, texts: Sequence[str]) -> list[str]:
        if not texts:
            raise ValueError("At least one text is required for embedding")
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("Embedding inputs must be non-empty strings")
        return list(texts)


class NvidiaEmbeddingProvider:
    provider_name = "nvidia"

    def __init__(
        self,
        *,
        api_key: SecretStr,
        base_url: str,
        model_name: str,
        timeout_seconds: float = 30,
        max_retries: int = 2,
        retry_base_seconds: float = 0.25,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        parsed = urlsplit(base_url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("NVIDIA_BASE_URL must be an HTTPS URL without user info or query")
        if not api_key.get_secret_value().strip():
            raise ValueError("NVIDIA_API_KEY must not be empty")
        if not model_name.strip():
            raise ValueError("NVIDIA_EMBEDDING_MODEL must not be empty")
        if (
            timeout_seconds <= 0
            or timeout_seconds > 300
            or max_retries < 0
            or max_retries > 5
            or retry_base_seconds < 0
            or retry_base_seconds > 5
        ):
            raise ValueError("Timeout and retry settings exceed their supported bounds")
        self.model_name = model_name.strip()
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._max_retries = max_retries
        self._retry_base_seconds = retry_base_seconds
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def embed(
        self,
        texts: Sequence[str],
        *,
        input_type: EmbeddingInputType = "document",
    ) -> EmbeddingResponse:
        if not texts:
            raise ValueError("At least one text is required for embedding")
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("Embedding inputs must be non-empty strings")
        inputs = list(texts)
        is_e5 = self.model_name.rsplit("/", 1)[-1].casefold().startswith("e5")
        if is_e5:
            prefix = "query: " if input_type == "query" else "passage: "
            request_input = [prefix + text for text in inputs]
        else:
            request_input = inputs
        started = time.perf_counter()
        payload: dict[str, object] = {
            "model": self.model_name,
            "input": request_input,
            "encoding_format": "float",
        }
        response = await self._post_with_retries(payload)
        try:
            body = response.json()
            data = body["data"]
            if not isinstance(data, list) or len(data) != len(inputs):
                raise ValueError("Embedding response count does not match request")
            indexed = sorted(data, key=lambda item: int(item["index"]))
            if [int(item["index"]) for item in indexed] != list(range(len(inputs))):
                raise ValueError("Embedding response indexes are incomplete or duplicated")
            vectors = [[float(value) for value in item["embedding"]] for item in indexed]
            usage = body.get("usage")
            token_count = (
                int(usage["total_tokens"])
                if isinstance(usage, dict) and usage.get("total_tokens") is not None
                else None
            )
            returned_model = body.get("model", self.model_name)
            if not isinstance(returned_model, str) or not returned_model.strip():
                raise ValueError("Embedding response has no model identifier")
            returned_model = returned_model.strip()
        except (ValueError, TypeError, KeyError, IndexError, ValidationError) as exc:
            raise ProviderResponseError(
                "NVIDIA returned an invalid embeddings response",
                provider=self.provider_name,
                model=self.model_name,
                status_code=response.status_code,
            ) from exc
        return EmbeddingResponse(
            provider=self.provider_name,
            model=returned_model,
            vectors=vectors,
            token_count=token_count,
            latency_ms=(time.perf_counter() - started) * 1000,
        )

    async def _post_with_retries(self, payload: dict[str, object]) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._client.post(
                    f"{self._base_url}/embeddings",
                    headers={
                        "Authorization": f"Bearer {self._api_key.get_secret_value()}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
            except httpx.TimeoutException as exc:
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_base_seconds * (2**attempt))
                    continue
                raise ProviderTimeoutError(
                    "NVIDIA embedding request timed out",
                    provider=self.provider_name,
                    model=self.model_name,
                ) from exc
            except httpx.NetworkError as exc:
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_base_seconds * (2**attempt))
                    continue
                raise ProviderConnectionError(
                    "Unable to connect to the NVIDIA embeddings endpoint",
                    provider=self.provider_name,
                    model=self.model_name,
                ) from exc

            if response.status_code == 401:
                raise ProviderAuthenticationError(
                    "NVIDIA rejected the configured credentials",
                    provider=self.provider_name,
                    model=self.model_name,
                    status_code=response.status_code,
                )
            if response.status_code == 400:
                raise ProviderBadRequestError(
                    "NVIDIA rejected the embedding request",
                    provider=self.provider_name,
                    model=self.model_name,
                    status_code=response.status_code,
                )
            if response.status_code == 429:
                retry_after = self._retry_after(response)
                if attempt < self._max_retries:
                    await asyncio.sleep(
                        min(retry_after or self._retry_base_seconds * (2**attempt), 30)
                    )
                    continue
                raise ProviderRateLimitError(
                    "NVIDIA embedding rate limit exceeded",
                    provider=self.provider_name,
                    model=self.model_name,
                    status_code=response.status_code,
                    retry_after_seconds=retry_after,
                )
            if response.status_code >= 500:
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_base_seconds * (2**attempt))
                    continue
                raise ProviderUnavailableError(
                    "NVIDIA embeddings service is unavailable",
                    provider=self.provider_name,
                    model=self.model_name,
                    status_code=response.status_code,
                )
            if response.is_error:
                raise ProviderError(
                    "NVIDIA embeddings request failed",
                    provider=self.provider_name,
                    model=self.model_name,
                    status_code=response.status_code,
                )
            return response
        raise ProviderUnavailableError(
            "NVIDIA embeddings request exhausted its retry budget",
            provider=self.provider_name,
            model=self.model_name,
        )

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        if value is None:
            return None
        try:
            return max(float(value), 0)
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(value)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                return max((retry_at - datetime.now(UTC)).total_seconds(), 0)
            except (TypeError, ValueError, OverflowError):
                return None


def embedding_api_key(value: str | None) -> SecretStr | None:
    """Convert optional environment input without exposing its value."""
    return SecretStr(value) if value and value.strip() else None
