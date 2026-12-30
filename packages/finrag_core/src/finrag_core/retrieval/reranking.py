"""Optional local cross-encoder reranking."""

import asyncio
import importlib
import math
from collections.abc import Sequence
from typing import Protocol


class RerankerError(RuntimeError):
    """Raised when the configured reranker cannot produce valid scores."""


class EvidenceReranker(Protocol):
    async def rerank(self, query: str, documents: Sequence[str]) -> list[float]:
        """Return one relevance probability in [0, 1] per input document."""


class CrossEncoderReranker:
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
        if not 1 <= batch_size <= 512:
            raise ValueError("batch_size must be between 1 and 512")
        self.model_name = model_name.strip()
        self.batch_size = batch_size
        self.device = device
        self._model = model
        self._load_lock = asyncio.Lock()

    async def rerank(self, query: str, documents: Sequence[str]) -> list[float]:
        if not query.strip():
            raise ValueError("query must not be empty")
        if any(not document.strip() for document in documents):
            raise ValueError("reranker documents must not be empty")
        if not documents:
            return []
        model = await self._load_model()
        pairs = [(query, document) for document in documents]
        try:
            scores = await asyncio.to_thread(self._predict, model, pairs)
        except RerankerError:
            raise
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise RerankerError("Cross-encoder reranking failed") from exc
        return scores

    async def _load_model(self) -> object:
        if self._model is not None:
            return self._model
        async with self._load_lock:
            if self._model is not None:
                return self._model
            try:
                module = importlib.import_module("sentence_transformers")
                encoder = module.__dict__["CrossEncoder"]
                self._model = await asyncio.to_thread(
                    encoder,
                    self.model_name,
                    device=self.device,
                )
            except (ImportError, KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
                raise RerankerError(
                    "Install the optional indexing extra and configure a cross-encoder model"
                ) from exc
            return self._model

    def _predict(self, model: object, pairs: list[tuple[str, str]]) -> list[float]:
        predict = getattr(model, "predict", None)
        if not callable(predict):
            raise RerankerError("Configured cross-encoder does not provide predict()")
        raw_scores = predict(pairs, batch_size=self.batch_size, show_progress_bar=False)
        if hasattr(raw_scores, "tolist"):
            raw_scores = raw_scores.tolist()
        if not isinstance(raw_scores, list) or len(raw_scores) != len(pairs):
            raise RerankerError("Cross-encoder returned a different number of scores")
        probabilities: list[float] = []
        for raw_score in raw_scores:
            if isinstance(raw_score, list):
                if len(raw_score) != 1:
                    raise RerankerError("Cross-encoder must return one logit per document")
                raw_score = raw_score[0]
            if not isinstance(raw_score, (int, float)) or not math.isfinite(raw_score):
                raise RerankerError("Cross-encoder returned a non-finite score")
            score = float(raw_score)
            if score >= 0:
                probability = 1 / (1 + math.exp(-min(score, 709)))
            else:
                exponent = math.exp(max(score, -709))
                probability = exponent / (1 + exponent)
            probabilities.append(probability)
        return probabilities
