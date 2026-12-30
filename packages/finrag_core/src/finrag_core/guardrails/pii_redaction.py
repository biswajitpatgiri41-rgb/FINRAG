"""Best-effort PII and secret redaction for logs and model-facing text."""

import re

_PATTERNS = (
    (re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE), "[REDACTED_EMAIL]"),
    (re.compile(r"\b(?:\+?1[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]\d{4}\b"), "[REDACTED_PHONE]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    (
        re.compile(r"\b(?:4\d{12}(?:\d{3})?|5[1-5]\d{14}|3[47]\d{13}|6(?:011|5\d{2})\d{12})\b"),
        "[REDACTED_CARD]",
    ),
    (
        re.compile(
            r"(?i)\b(api[_ -]?key|token|secret|password|authorization)\b\s*[:=]\s*(?:Bearer\s+)?[^\s,;]+"
        ),
        "[REDACTED_SECRET]",
    ),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~-]+\b", re.IGNORECASE), "[REDACTED_BEARER]"),
)


def redact_sensitive_text(text: str) -> str:
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    redacted = text
    for pattern, replacement in _PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def contains_sensitive_data(text: str) -> bool:
    return redact_sensitive_text(text) != text
