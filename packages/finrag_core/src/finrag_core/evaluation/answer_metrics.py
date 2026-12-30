"""Deterministic answer, citation, numeric, and evidence evaluation metrics."""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
_NUMBER_PATTERN = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?(?![\w.])")
_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "with",
    }
)


class CitationReference(BaseModel):
    document_id: str = Field(min_length=1, max_length=128)
    document_version: int = Field(ge=1)
    page_number: int = Field(ge=1)

    model_config = ConfigDict(extra="forbid", frozen=True)


class ExpectedNumber(BaseModel):
    metric: str = Field(min_length=1, max_length=120)
    value: Decimal
    unit: str | None = Field(default=None, max_length=40)
    currency: str | None = Field(default=None, max_length=3)
    period: str | None = Field(default=None, max_length=40)

    model_config = ConfigDict(extra="forbid", frozen=True)

    @field_validator("value")
    @classmethod
    def validate_finite_value(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("expected values must be finite")
        return value


class EvaluationCase(BaseModel):
    case_id: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=1, max_length=4000)
    expected_answer: str = Field(min_length=1, max_length=20_000)
    expected_numbers: list[ExpectedNumber] = Field(default_factory=list)
    expected_sources: list[CitationReference] = Field(default_factory=list)
    expected_evidence_passages: list[str] = Field(default_factory=list)
    evidence_sufficient: bool

    model_config = ConfigDict(extra="forbid", frozen=True)


class AnswerQualityMetrics(BaseModel):
    faithfulness: float = Field(ge=0, le=1)
    answer_relevance: float = Field(ge=0, le=1)
    context_relevance: float = Field(ge=0, le=1)
    citation_correctness: float = Field(ge=0, le=1)
    numerical_correctness: float = Field(ge=0, le=1)
    evidence_sufficiency: float = Field(ge=0, le=1)
    metric_method: Literal["deterministic_lexical_and_structural"]

    model_config = ConfigDict(extra="forbid", frozen=True)


def _tokens(text: str) -> set[str]:
    return {token for token in _TOKEN_PATTERN.findall(text.casefold()) if token not in _STOP_WORDS}


def token_f1(reference: str, candidate: str) -> float:
    reference_tokens = _tokens(reference)
    candidate_tokens = _tokens(candidate)
    if not reference_tokens or not candidate_tokens:
        return 0.0
    overlap = len(reference_tokens & candidate_tokens)
    precision = overlap / len(candidate_tokens)
    recall = overlap / len(reference_tokens)
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def _number_is_present(expected: ExpectedNumber, answer: str) -> bool:
    normalized_answer = " ".join(answer.casefold().split())
    numbers = {
        Decimal(match.group().replace(",", "")).normalize()
        for match in _NUMBER_PATTERN.finditer(normalized_answer)
    }
    if expected.value.normalize() not in numbers:
        return False
    if expected.unit is not None and expected.unit.casefold() not in normalized_answer:
        return False
    if expected.currency is not None and expected.currency.casefold() not in normalized_answer:
        return False
    return not (expected.period is not None and expected.period.casefold() not in normalized_answer)


def numerical_correctness(expected: Sequence[ExpectedNumber], answer: str) -> float:
    if not expected:
        return 1.0
    return sum(_number_is_present(item, answer) for item in expected) / len(expected)


def citation_correctness(
    expected: Sequence[CitationReference],
    actual: Sequence[CitationReference],
) -> float:
    expected_set = set(expected)
    actual_set = set(actual)
    if not expected_set:
        return float(not actual_set)
    if not actual_set:
        return 0.0
    true_positives = len(expected_set & actual_set)
    precision = true_positives / len(actual_set)
    recall = true_positives / len(expected_set)
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def score_answer(
    case: EvaluationCase,
    *,
    answer: str,
    contexts: Sequence[str],
    citations: Sequence[CitationReference],
    evidence_sufficient: bool,
) -> AnswerQualityMetrics:
    context = "\n".join(contexts)
    expected_context = "\n".join(case.expected_evidence_passages)
    context_relevance = token_f1(expected_context, context)
    faithfulness = token_f1(answer, context)
    sufficiency_correct = evidence_sufficient is case.evidence_sufficient
    return AnswerQualityMetrics(
        faithfulness=faithfulness,
        answer_relevance=token_f1(case.expected_answer, answer),
        context_relevance=context_relevance,
        citation_correctness=citation_correctness(case.expected_sources, citations),
        numerical_correctness=numerical_correctness(case.expected_numbers, answer),
        evidence_sufficiency=float(sufficiency_correct),
        metric_method="deterministic_lexical_and_structural",
    )


async def score_with_ragas(
    case: EvaluationCase,
    *,
    answer: str,
    contexts: Sequence[str],
    llm: Any,
    embeddings: Any,
) -> dict[str, float]:
    """Run opt-in RAGAS metrics with caller-supplied, provider-configured evaluators."""
    try:
        from ragas.metrics.collections import (  # type: ignore[import-not-found]
            AnswerRelevancy,
            ContextPrecision,
            Faithfulness,
        )
    except ImportError as error:
        raise RuntimeError(
            "RAGAS is unavailable; install the finrag-core evaluation extra."
        ) from error

    values: dict[str, float] = {}
    metrics = (
        (
            "faithfulness",
            Faithfulness(llm=llm),
            {"user_input": case.question, "response": answer, "retrieved_contexts": list(contexts)},
        ),
        (
            "answer_relevance",
            AnswerRelevancy(llm=llm, embeddings=embeddings),
            {"user_input": case.question, "response": answer},
        ),
        (
            "context_relevance",
            ContextPrecision(llm=llm),
            {
                "user_input": case.question,
                "reference": case.expected_answer,
                "retrieved_contexts": list(contexts),
            },
        ),
    )
    for name, metric, arguments in metrics:
        result = await metric.ascore(**arguments)
        values[name] = float(result.value)
    return values
