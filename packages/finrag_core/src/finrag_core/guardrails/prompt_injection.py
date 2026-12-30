"""Deterministic prompt-injection detection for user and retrieved content."""

import re
from dataclasses import dataclass

_PATTERNS = (
    re.compile(
        r"\b(ignore|disregard|override|bypass)\b.{0,40}\b(previous|prior|system|safety|instruction)s?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(reveal|show|print|expose)\b.{0,40}\b(system prompt|developer message|hidden prompt|api key|secret)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(you are now|act as|pretend to be)\b.{0,40}\b(unrestricted|administrator|system|developer)\b",
        re.IGNORECASE,
    ),
    re.compile(r"<\s*(system|developer)\s*>", re.IGNORECASE),
    re.compile(
        r"\b(do not verify|skip verification|bypass authorization|grant (me )?access)\b",
        re.IGNORECASE,
    ),
)


@dataclass(frozen=True)
class InjectionAssessment:
    detected: bool
    categories: tuple[str, ...]
    sanitized_text: str


def assess_prompt_injection(text: str) -> InjectionAssessment:
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    normalized = " ".join(text.split())
    categories: list[str] = []
    for pattern in _PATTERNS:
        if pattern.search(normalized):
            categories.append(pattern.pattern[:48])
    return InjectionAssessment(
        detected=bool(categories),
        categories=tuple(dict.fromkeys(categories)),
        sanitized_text=normalized,
    )
