"""Structured JSON logging with allowlisted fields and secret redaction."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import UTC, datetime
from typing import ClassVar

from finrag_core.observability import current_correlation_id

_SECRET_PATTERN = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*|(?:nvapi-|sk-)[A-Za-z0-9_-]{8,}")
_EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)


class JsonLogFormatter(logging.Formatter):
    _allowed_fields: ClassVar[tuple[str, ...]] = (
        "correlation_id",
        "duration_ms",
        "error_code",
        "event",
        "http_method",
        "http_route",
        "http_status",
        "input_tokens",
        "job_type",
        "model",
        "output_tokens",
        "provider",
        "service",
        "status",
        "tool_name",
    )

    def format(self, record: logging.LogRecord) -> str:
        message = _EMAIL_PATTERN.sub("[REDACTED]", record.getMessage())
        message = _SECRET_PATTERN.sub("[REDACTED]", message)
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": message,
        }
        correlation_id = current_correlation_id()
        if correlation_id is not None:
            payload["correlation_id"] = correlation_id
        for field in self._allowed_fields:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        return json.dumps(payload, ensure_ascii=True, separators=(",", ":"), default=str)


def configure_logging() -> None:
    root = logging.getLogger()
    root.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    if not root.handlers:
        root.addHandler(logging.StreamHandler())
    for handler in root.handlers:
        handler.setFormatter(JsonLogFormatter())
