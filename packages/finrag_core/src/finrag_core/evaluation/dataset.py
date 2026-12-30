"""Versioned, provenance-checked FINRAG golden evaluation datasets."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from finrag_core.evaluation.answer_metrics import EvaluationCase


class GoldenChunk(BaseModel):
    chunk_id: UUID
    text: str = Field(min_length=1)

    model_config = ConfigDict(extra="forbid", frozen=True)


class GoldenPage(BaseModel):
    page_number: int = Field(ge=1)
    chunks: list[GoldenChunk] = Field(min_length=1)

    model_config = ConfigDict(extra="forbid", frozen=True)


class GoldenDocument(BaseModel):
    document_id: UUID
    document_version: int = Field(ge=1)
    title: str = Field(min_length=1)
    synthetic: bool
    pages: list[GoldenPage] = Field(min_length=1)

    model_config = ConfigDict(extra="forbid", frozen=True)


class GoldenDataset(BaseModel):
    dataset_name: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=40)
    license: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=1000)
    documents: list[GoldenDocument] = Field(min_length=1)
    cases: list[EvaluationCase] = Field(min_length=1)

    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="after")
    def validate_case_provenance(self) -> GoldenDataset:
        documents = {str(document.document_id): document for document in self.documents}
        chunk_ids: set[UUID] = set()
        for document in self.documents:
            for page in document.pages:
                for chunk in page.chunks:
                    if chunk.chunk_id in chunk_ids:
                        raise ValueError(f"duplicate golden chunk ID: {chunk.chunk_id}")
                    chunk_ids.add(chunk.chunk_id)
        for case in self.cases:
            passages = set(case.expected_evidence_passages)
            resolved_passages: set[str] = set()
            for source in case.expected_sources:
                source_document = documents.get(source.document_id)
                if (
                    source_document is None
                    or source_document.document_version != source.document_version
                ):
                    raise ValueError(f"case {case.case_id} references an unknown document version")
                source_page = next(
                    (
                        item
                        for item in source_document.pages
                        if item.page_number == source.page_number
                    ),
                    None,
                )
                if source_page is None:
                    raise ValueError(f"case {case.case_id} references an unknown page")
                resolved_passages.update(chunk.text for chunk in source_page.chunks)
            if not passages.issubset(resolved_passages):
                raise ValueError(
                    f"case {case.case_id} contains evidence absent from its source page"
                )
            if case.evidence_sufficient and not case.expected_sources:
                raise ValueError(
                    f"case {case.case_id} requires sources when evidence is sufficient"
                )
            if not case.evidence_sufficient and case.expected_sources:
                raise ValueError(
                    f"case {case.case_id} cannot cite sources when evidence is insufficient"
                )
        return self


def load_golden_dataset(path: Path | None = None) -> GoldenDataset:
    dataset_path = (
        path
        if path is not None
        else Path(__file__).with_name("datasets") / "financial_golden_v1.json"
    )
    try:
        payload = json.loads(dataset_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not load golden dataset at {dataset_path}") from error
    return GoldenDataset.model_validate(payload)
