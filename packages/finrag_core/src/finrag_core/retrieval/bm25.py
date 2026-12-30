"""Workspace-scoped BM25 indexes built from persisted canonical chunks."""

import re
from dataclasses import dataclass
from uuid import UUID

from rank_bm25 import BM25Okapi  # type: ignore[import-untyped]

TOKEN_PATTERN = re.compile(r"[^\W_]+(?:[./%'-][^\W_]+)*", re.UNICODE)


def tokenize(text: str) -> list[str]:
    return TOKEN_PATTERN.findall(text.casefold())


@dataclass(frozen=True)
class BM25Document:
    workspace_id: UUID
    chunk_id: UUID
    document_id: UUID
    document_version_id: UUID
    page_number: int
    section: str | None
    source_type: str
    text: str
    metadata: dict[str, object]


@dataclass(frozen=True)
class BM25Hit:
    document: BM25Document
    score: float


class BM25Index:
    def __init__(self, *, workspace_id: UUID, documents: list[BM25Document]) -> None:
        if not documents:
            raise ValueError("BM25 index requires at least one chunk")
        if any(document.workspace_id != workspace_id for document in documents):
            raise ValueError("BM25 index cannot contain chunks from another workspace")
        self.workspace_id = workspace_id
        self.documents = tuple(documents)
        self._tokens = []
        for document in documents:
            persisted_tokens = document.metadata.get("bm25_tokens")
            tokens = (
                [token for token in persisted_tokens if isinstance(token, str)]
                if isinstance(persisted_tokens, list)
                else tokenize(document.text)
            )
            self._tokens.append(tokens or tokenize(document.text))
        if not any(self._tokens):
            raise ValueError("BM25 index contains no searchable terms")
        self._index = BM25Okapi(self._tokens)

    def search(self, query: str, *, limit: int = 10) -> list[BM25Hit]:
        if not query.strip():
            raise ValueError("query must not be empty")
        if limit < 1:
            raise ValueError("limit must be positive")
        scores = self._index.get_scores(tokenize(query))
        ranked = sorted(
            enumerate(scores),
            key=lambda result: (-float(result[1]), result[0]),
        )[:limit]
        return [
            BM25Hit(document=self.documents[index], score=float(score)) for index, score in ranked
        ]
