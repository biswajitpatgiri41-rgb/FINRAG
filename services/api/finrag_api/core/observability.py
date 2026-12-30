"""HTTP correlation IDs and privacy-safe request spans."""

from __future__ import annotations

import logging
import re
import time
from uuid import uuid4

from finrag_core.observability import (
    record_http_request,
    reset_correlation_id,
    set_correlation_id,
    tracer,
)
from opentelemetry.trace import Status, StatusCode
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("finrag.http")
_CORRELATION_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class RequestObservabilityMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        supplied = headers.get(b"x-correlation-id", b"").decode("ascii", errors="ignore")
        correlation_id = supplied if _CORRELATION_ID.fullmatch(supplied) else str(uuid4())
        correlation_token = set_correlation_id(correlation_id)
        scope.setdefault("state", {})["correlation_id"] = correlation_id
        method = scope.get("method", "UNKNOWN")
        status_code = 500
        started = time.perf_counter()

        async def correlated_send(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                response_headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"x-correlation-id"
                ]
                response_headers.append((b"x-correlation-id", correlation_id.encode("ascii")))
                message = {**message, "headers": response_headers}
            await send(message)

        try:
            with tracer().start_as_current_span("http.server") as span:
                span.set_attribute("http.request.method", method)
                span.set_attribute("finrag.correlation_id", correlation_id)
                try:
                    await self.app(scope, receive, correlated_send)
                except BaseException as error:
                    span.set_status(Status(StatusCode.ERROR))
                    span.set_attribute("error.type", type(error).__name__)
                    raise
                finally:
                    route = scope.get("route")
                    route_template = getattr(route, "path", "unmatched")
                    span.set_attribute("http.route", route_template)
                    span.set_attribute("http.response.status_code", status_code)
                    record_http_request(
                        method=method,
                        route=route_template,
                        status_code=status_code,
                        duration_ms=(time.perf_counter() - started) * 1000,
                    )
                    logger.info(
                        "http_request_completed",
                        extra={
                            "event": "http_request_completed",
                            "http_method": method,
                            "http_route": route_template,
                            "http_status": status_code,
                            "duration_ms": round((time.perf_counter() - started) * 1000, 3),
                        },
                    )
        finally:
            reset_correlation_id(correlation_token)
