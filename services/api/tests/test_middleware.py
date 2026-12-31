from finrag_api.core.middleware import SecretRedactionAndAuditMiddleware
from starlette.types import Message, Receive, Scope, Send


async def test_secret_redaction_middleware_does_not_buffer_mcp_sse_stream() -> None:
    sent: list[Message] = []

    async def app(_: Scope, __: Receive, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"text/event-stream")],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": b'event: message\ndata: {"id":1}\n\n',
                "more_body": True,
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": b"",
                "more_body": False,
            }
        )

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def record_send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/mcp",
        "headers": [],
        "query_string": b"",
        "server": ("localhost", 8000),
        "client": ("127.0.0.1", 50000),
        "scheme": "http",
    }

    await SecretRedactionAndAuditMiddleware(app)(scope, receive, record_send)

    assert len(sent) == 3
    assert sent[0]["type"] == "http.response.start"
    assert sent[1]["type"] == "http.response.body"
    assert sent[1]["body"] == b'event: message\ndata: {"id":1}\n\n'
    assert sent[1]["more_body"] is True
    assert sent[2]["more_body"] is False
