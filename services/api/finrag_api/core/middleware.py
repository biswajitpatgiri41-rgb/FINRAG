"""Request-body limits for multipart document uploads."""

import json
import time
from collections import defaultdict, deque

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class UploadRequestTooLarge(Exception):
    """Raised when a document multipart request exceeds its configured ceiling."""


class DocumentUploadBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, *, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    @staticmethod
    def _is_document_upload(scope: Scope) -> bool:
        if scope["method"] != "POST":
            return False
        parts = scope["path"].rstrip("/").split("/")
        return (
            len(parts) == 6
            and parts[1:4] == ["api", "v1", "workspaces"]
            and parts[5] == "documents"
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self._is_document_upload(scope):
            await self.app(scope, receive, send)
            return

        headers = dict(scope["headers"])
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                declared_length = 0
            if declared_length > self.max_body_bytes:
                await self._send_too_large(send)
                return

        received_bytes = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_body_bytes:
                    raise UploadRequestTooLarge
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except UploadRequestTooLarge:
            if not response_started:
                await self._send_too_large(send)

    async def _send_too_large(self, send: Send) -> None:
        body = json.dumps({"detail": "Upload request exceeds the configured limit"}).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


class RequestRateLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        requests: int,
        window_seconds: int,
    ) -> None:
        self.app = app
        self.requests = requests
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        ip = client[0] if client else "unknown"
        cookies = dict(
            item.split("=", 1)
            for item in (
                header.decode("latin-1")
                for name, header in scope.get("headers", [])
                if name.lower() == b"cookie"
            )
            for item in item.split(";")
            if "=" in item
        )
        session_key = cookies.get("finrag_access", "")
        key = f"{ip}:{session_key[:16]}" if session_key else ip
        now = time.monotonic()
        events = self._events[key]
        while events and now - events[0] > self.window_seconds:
            events.popleft()
        if len(events) >= self.requests:
            body = json.dumps({"detail": "Rate limit exceeded"}).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"retry-after", str(self.window_seconds).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        events.append(now)
        await self.app(scope, receive, send)


SENSITIVE_KEYS = {
    "api_key",
    "nvidia_api_key",
    "authorization",
    "cookie",
    "password",
    "secret",
    "token",
}


def _redact_sensitive(value: object) -> object:
    if isinstance(value, dict):
        redacted: dict[str, object] = {}
        for key, item in value.items():
            if str(key).lower() in SENSITIVE_KEYS:
                redacted[str(key)] = "[REDACTED]"
            else:
                redacted[str(key)] = _redact_sensitive(item)
        return redacted
    if isinstance(value, list):
        return [_redact_sensitive(item) for item in value]
    if isinstance(value, str):
        return (
            "[REDACTED]"
            if len(value) > 0 and value.startswith(("Bearer ", "nvapi-", "sk-"))
            else value
        )
    return value


class SecretRedactionAndAuditMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        status_code = 0
        start_message: Message | None = None
        body_parts: list[bytes] = []
        stream_passthrough = False

        async def audited_send(message: Message) -> None:
            nonlocal status_code, start_message, stream_passthrough
            if message["type"] == "http.response.start":
                status_code = message["status"]
                start_message = message
                content_type = next(
                    (
                        value.decode("latin-1").split(";", 1)[0].strip().lower()
                        for name, value in message["headers"]
                        if name.lower() == b"content-type"
                    ),
                    "",
                )
                stream_passthrough = not (
                    content_type == "application/json" or content_type.endswith("+json")
                )
                if stream_passthrough:
                    await send(message)
                return
            if message["type"] == "http.response.body":
                if stream_passthrough:
                    await send(message)
                    return
                body_parts.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                body = b"".join(body_parts)
                if body:
                    try:
                        payload = json.loads(body)
                        payload = _redact_sensitive(payload)
                        body = json.dumps(payload, ensure_ascii=True).encode("utf-8")
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        pass
                if start_message is not None:
                    headers = [
                        (name, value)
                        for name, value in start_message["headers"]
                        if name.lower() != b"content-length"
                    ]
                    headers.append((b"content-length", str(len(body)).encode("ascii")))
                    await send(
                        {
                            "type": "http.response.start",
                            "status": status_code,
                            "headers": headers,
                        }
                    )
                await send(
                    {
                        "type": "http.response.body",
                        "body": body,
                        "more_body": False,
                    }
                )
                return

        await self.app(scope, receive, audited_send)
