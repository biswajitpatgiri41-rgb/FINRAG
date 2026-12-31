import asyncio
import json
import os
import ssl
from collections.abc import Callable

import httpx
import pytest
from finrag_core.providers.base import ChatMessage, ChatRequest, ChatTool, FunctionDefinition
from finrag_core.providers.errors import (
    ProviderAuthenticationError,
    ProviderBadRequestError,
    ProviderConfigurationError,
    ProviderConnectionError,
    ProviderError,
    ProviderIncompleteStreamError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from finrag_core.providers.nvidia import NvidiaChatProvider, NvidiaProviderConfig
from finrag_core.providers.registry import ModelGateway, ProviderRegistry
from pydantic import BaseModel, SecretStr, ValidationError

MODEL = "configured-primary-model"
KEY = "test-nvidia-api-key"
SECONDARY_KEY = "test-secondary-nvidia-api-key"


def _create_provider(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    max_retries: int = 0,
) -> tuple[NvidiaChatProvider, httpx.AsyncClient]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    config = NvidiaProviderConfig(
        api_key=SecretStr(KEY),
        secondary_api_key=SecretStr(SECONDARY_KEY),
        model=MODEL,
        secondary_model="configured-secondary-model",
        max_retries=max_retries,
        retry_base_seconds=0,
        retry_max_delay_seconds=0,
    )
    return NvidiaChatProvider(config, client=client), client


def _completion(
    *,
    message: dict[str, object] | None = None,
    usage: dict[str, int] | None = None,
) -> dict[str, object]:
    return {
        "id": "request-123",
        "model": MODEL,
        "choices": [
            {
                "index": 0,
                "message": message or {"role": "assistant", "content": "Answer"},
                "finish_reason": "stop",
            }
        ],
        "usage": usage or {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
    }


@pytest.mark.asyncio
async def test_complete_validates_response_tracks_usage_and_sends_configured_model() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_completion())

    provider, client = _create_provider(handler)
    try:
        result = await provider.complete(
            ChatRequest(
                messages=[ChatMessage(role="user", content="Question")],
                max_tokens=25,
            )
        )
    finally:
        await client.aclose()

    assert result.request_id == "request-123"
    assert result.provider == "nvidia"
    assert result.model == MODEL
    assert result.usage is not None and result.usage.total_tokens == 10
    assert result.latency_ms >= 0
    assert str(seen[0].url) == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert seen[0].headers["Authorization"] == f"Bearer {KEY}"
    assert seen[0].headers["Content-Type"] == "application/json"
    assert seen[0].headers["Accept"] == "application/json"
    request_payload = json.loads(seen[0].content)
    assert request_payload["model"] == MODEL
    assert request_payload["messages"] == [{"role": "user", "content": "Question"}]
    assert request_payload["max_tokens"] == 25
    assert KEY not in result.model_dump_json()


@pytest.mark.asyncio
async def test_secondary_model_uses_its_own_api_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_completion())

    provider, client = _create_provider(handler)
    try:
        await provider.complete(
            ChatRequest(
                model="configured-secondary-model",
                messages=[ChatMessage(role="user", content="Question")],
            )
        )
    finally:
        await client.aclose()

    assert seen[0].headers["Authorization"] == f"Bearer {SECONDARY_KEY}"
    assert json.loads(seen[0].content)["model"] == "configured-secondary-model"


@pytest.mark.asyncio
async def test_primary_failure_does_not_fall_back_to_secondary_model() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(503, json={"error": "temporarily unavailable"})

    provider, client = _create_provider(handler)
    try:
        with pytest.raises(ProviderUnavailableError):
            await provider.complete(
                ChatRequest(messages=[ChatMessage(role="user", content="Question")])
            )
    finally:
        await client.aclose()

    assert len(seen) == 1
    assert seen[0].headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(seen[0].content)["model"] == MODEL


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "error_type"),
    [
        (400, ProviderBadRequestError),
        (401, ProviderAuthenticationError),
        (429, ProviderRateLimitError),
        (503, ProviderUnavailableError),
    ],
)
async def test_http_errors_are_normalized_without_provider_body(
    status_code: int,
    error_type: type[ProviderError],
) -> None:
    provider, client = _create_provider(lambda _: httpx.Response(status_code, json={"error": KEY}))
    try:
        with pytest.raises(error_type) as caught:
            await provider.complete(
                ChatRequest(
                    messages=[ChatMessage(role="user", content="Question")],
                    max_tokens=25,
                )
            )
    finally:
        await client.aclose()

    assert KEY not in str(caught.value)
    assert caught.value.status_code == status_code


@pytest.mark.asyncio
async def test_rate_limit_retry_is_bounded_and_honors_retry_after_cap() -> None:
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "120"})
        return httpx.Response(200, json=_completion())

    provider, client = _create_provider(handler, max_retries=1)
    try:
        result = await provider.complete(
            ChatRequest(messages=[ChatMessage(role="user", content="Question")])
        )
    finally:
        await client.aclose()

    assert result.request_id == "request-123"
    assert attempts == 2


@pytest.mark.asyncio
async def test_transient_network_failure_retries_but_certificate_failure_does_not() -> None:
    attempts = 0

    def flaky(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ConnectError("temporary network failure", request=request)
        return httpx.Response(200, json=_completion())

    provider, client = _create_provider(flaky, max_retries=1)
    try:
        await provider.complete(
            ChatRequest(messages=[ChatMessage(role="user", content="Question")])
        )
    finally:
        await client.aclose()
    assert attempts == 2

    attempts = 0

    def bad_certificate(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        error = httpx.ConnectError("TLS validation failed", request=request)
        error.__cause__ = ssl.SSLCertVerificationError("invalid certificate")
        raise error

    provider, client = _create_provider(bad_certificate, max_retries=3)
    try:
        with pytest.raises(ProviderConnectionError):
            await provider.complete(
                ChatRequest(messages=[ChatMessage(role="user", content="Question")])
            )
    finally:
        await client.aclose()
    assert attempts == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "error_type"),
    [
        (401, ProviderAuthenticationError),
        (404, ProviderBadRequestError),
    ],
)
async def test_authentication_and_unsupported_model_errors_are_not_retried(
    status_code: int,
    error_type: type[ProviderError],
) -> None:
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(status_code, json={"error": "details must not escape"})

    provider, client = _create_provider(handler, max_retries=3)
    try:
        with pytest.raises(error_type):
            await provider.complete(
                ChatRequest(messages=[ChatMessage(role="user", content="Question")])
            )
    finally:
        await client.aclose()

    assert attempts == 1


@pytest.mark.asyncio
async def test_invalid_json_and_invalid_tool_arguments_are_reported() -> None:
    provider, client = _create_provider(lambda _: httpx.Response(200, content=b"not-json"))
    try:
        with pytest.raises(ProviderResponseError, match="invalid JSON"):
            await provider.complete(
                ChatRequest(messages=[ChatMessage(role="user", content="Question")])
            )
    finally:
        await client.aclose()

    provider, client = _create_provider(
        lambda _: httpx.Response(
            200,
            json=_completion(
                message={
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "function": {"name": "lookup", "arguments": "{"},
                        }
                    ],
                }
            ),
        )
    )
    try:
        with pytest.raises(ProviderResponseError, match="tool arguments"):
            await provider.complete(
                ChatRequest(messages=[ChatMessage(role="user", content="Question")])
            )
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_tool_calls_are_typed_and_arguments_are_json_objects() -> None:
    request_payloads: list[dict[str, object]] = []
    response = _completion(
        message={
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "call-1",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": '{"ticker":"FINR"}'},
                }
            ],
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        request_payloads.append(json.loads(request.content))
        return httpx.Response(200, json=response)

    provider, client = _create_provider(handler)
    try:
        result = await provider.complete(
            ChatRequest(
                messages=[ChatMessage(role="user", content="Lookup")],
                tools=[
                    ChatTool(
                        function=FunctionDefinition(
                            name="lookup",
                            parameters={"type": "object"},
                        )
                    )
                ],
            )
        )
    finally:
        await client.aclose()

    call = result.choices[0].message.tool_calls
    assert call is not None
    assert call[0].arguments == {"ticker": "FINR"}
    tools_payload = request_payloads[0].get("tools")
    assert isinstance(tools_payload, list) and isinstance(tools_payload[0], dict)
    function_payload = tools_payload[0].get("function")
    assert isinstance(function_payload, dict)
    assert function_payload.get("name") == "lookup"


class ResearchAnswer(BaseModel):
    conclusion: str


@pytest.mark.asyncio
async def test_structured_completion_validates_schema() -> None:
    provider, client = _create_provider(
        lambda _: httpx.Response(
            200,
            json=_completion(
                message={
                    "role": "assistant",
                    "content": '{"conclusion":"supported"}',
                }
            ),
        )
    )
    gateway = ModelGateway(
        ProviderRegistry({"nvidia": provider}),
        default_provider="nvidia",
    )
    try:
        result = await gateway.complete_structured(
            ChatRequest(messages=[ChatMessage(role="user", content="Research")]),
            ResearchAnswer,
        )
    finally:
        await client.aclose()

    assert result.parsed == ResearchAnswer(conclusion="supported")


@pytest.mark.asyncio
async def test_structured_completion_rejects_invalid_schema() -> None:
    provider, client = _create_provider(
        lambda _: httpx.Response(
            200,
            json=_completion(message={"role": "assistant", "content": '{"other":1}'}),
        )
    )
    gateway = ModelGateway(
        ProviderRegistry({"nvidia": provider}),
        default_provider="nvidia",
    )
    try:
        with pytest.raises(ProviderResponseError, match="structured output"):
            await gateway.complete_structured(
                ChatRequest(messages=[ChatMessage(role="user", content="Research")]),
                ResearchAnswer,
            )
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_stream_yields_tool_deltas_usage_and_final_marker() -> None:
    chunks = [
        {
            "id": "stream-1",
            "model": MODEL,
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call-stream",
                                "function": {"name": "lookup", "arguments": '{"ticker":'},
                            }
                        ],
                    },
                    "finish_reason": None,
                }
            ],
        },
        {
            "id": "stream-1",
            "model": MODEL,
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "function": {"arguments": '"FINR"}'},
                            }
                        ]
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
        },
    ]
    sse = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
    provider, client = _create_provider(
        lambda _: httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
    )
    try:
        events = [
            event
            async for event in provider.stream(
                ChatRequest(messages=[ChatMessage(role="user", content="Lookup")])
            )
        ]
    finally:
        await client.aclose()

    assert events[0].choices[0].tool_calls[0].name == "lookup"
    assert events[1].usage is not None and events[1].usage.total_tokens == 3
    assert events[-1].done is True
    assert events[-1].latency_ms is not None


@pytest.mark.asyncio
async def test_stream_parses_text_and_ignores_empty_sse_events() -> None:
    chunk = {
        "id": "stream-2",
        "model": MODEL,
        "choices": [
            {
                "index": 0,
                "delta": {"role": "assistant", "content": "Ready"},
                "finish_reason": "stop",
            }
        ],
    }
    sse = f"data:\n\n: heartbeat\n\ndata: {json.dumps(chunk)}\n\n"
    sse += "data: [DONE]\n\n"
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    provider, client = _create_provider(handler)
    try:
        events = [
            event
            async for event in provider.stream(
                ChatRequest(messages=[ChatMessage(role="user", content="Question")])
            )
        ]
    finally:
        await client.aclose()

    assert len(events) == 2
    assert events[0].choices[0].content == "Ready"
    assert events[-1].done is True
    assert seen[0].headers["Accept"] == "text/event-stream"
    stream_payload = json.loads(seen[0].content)
    assert stream_payload["stream"] is True
    assert stream_payload["stream_options"] == {"include_usage": True}


@pytest.mark.asyncio
async def test_stream_normalizes_malformed_and_provider_error_events() -> None:
    for sse, expected_error in [
        ("data: {bad-json}\n\n", ProviderResponseError),
        (
            'event: error\ndata: {"error":{"status":429}}\n\n',
            ProviderRateLimitError,
        ),
    ]:

        def handler(_: httpx.Request, body: str = sse) -> httpx.Response:
            return httpx.Response(
                200,
                text=body,
                headers={"content-type": "text/event-stream"},
            )

        provider, client = _create_provider(handler)
        try:
            with pytest.raises(expected_error):
                _ = [
                    event
                    async for event in provider.stream(
                        ChatRequest(messages=[ChatMessage(role="user", content="Question")])
                    )
                ]
        finally:
            await client.aclose()


@pytest.mark.asyncio
async def test_stream_retries_a_rate_limit_error_event_before_emitting_content() -> None:
    calls = 0
    success = {
        "id": "stream-3",
        "model": MODEL,
        "choices": [
            {
                "index": 0,
                "delta": {"content": "Ready"},
                "finish_reason": "stop",
            }
        ],
    }

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        body = (
            'event: error\ndata: {"error":{"status":429}}\n\n'
            if calls == 1
            else f"data: {json.dumps(success)}\n\ndata: [DONE]\n\n"
        )
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    provider, client = _create_provider(handler, max_retries=1)
    try:
        events = [
            event
            async for event in provider.stream(
                ChatRequest(messages=[ChatMessage(role="user", content="Question")])
            )
        ]
    finally:
        await client.aclose()

    assert calls == 2
    assert events[-1].done is True


@pytest.mark.asyncio
async def test_stream_rejects_empty_response() -> None:
    provider, client = _create_provider(
        lambda _: httpx.Response(200, text="", headers={"content-type": "text/event-stream"})
    )
    try:
        with pytest.raises(ProviderIncompleteStreamError):
            _ = [
                event
                async for event in provider.stream(
                    ChatRequest(messages=[ChatMessage(role="user", content="Question")])
                )
            ]
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_stream_rejects_missing_completion_marker_or_finish_reason() -> None:
    chunk = {
        "id": "stream-1",
        "model": MODEL,
        "choices": [{"index": 0, "delta": {"content": "partial"}, "finish_reason": None}],
    }
    sse = f"data: {json.dumps(chunk)}\n\n"
    provider, client = _create_provider(
        lambda _: httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
    )
    try:
        with pytest.raises(ProviderIncompleteStreamError):
            _ = [
                event
                async for event in provider.stream(
                    ChatRequest(messages=[ChatMessage(role="user", content="Question")])
                )
            ]
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_stream_rejects_done_without_finish_reason() -> None:
    sse = 'data: {"id":"stream-1","choices":[]}\n\ndata: [DONE]\n\n'
    provider, client = _create_provider(
        lambda _: httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
    )
    try:
        with pytest.raises(ProviderIncompleteStreamError):
            _ = [
                event
                async for event in provider.stream(
                    ChatRequest(messages=[ChatMessage(role="user", content="Question")])
                )
            ]
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_timeout_normalizes_and_model_allowlist_is_enforced() -> None:
    def timeout(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("sensitive timeout detail")

    provider, client = _create_provider(timeout)
    try:
        with pytest.raises(ProviderTimeoutError):
            await provider.complete(
                ChatRequest(messages=[ChatMessage(role="user", content="Question")])
            )
        with pytest.raises(ProviderConfigurationError):
            await provider.complete(
                ChatRequest(
                    model="unconfigured-model",
                    messages=[ChatMessage(role="user", content="Question")],
                )
            )
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_provider_uses_independent_connect_and_read_timeouts() -> None:
    config = NvidiaProviderConfig(
        api_key=SecretStr(KEY),
        model=MODEL,
        timeout_seconds=30,
        connect_timeout_seconds=7,
        read_timeout_seconds=210,
    )
    provider = NvidiaChatProvider(config)
    try:
        assert provider._client.timeout.connect == 7
        assert provider._client.timeout.read == 210
        assert provider._client.timeout.write == 30
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_provider_limits_concurrent_requests() -> None:
    active = 0
    maximum_active = 0

    class TrackingTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            nonlocal active, maximum_active
            active += 1
            maximum_active = max(maximum_active, active)
            await asyncio.sleep(0.01)
            active -= 1
            return httpx.Response(200, json=_completion(), request=request)

    client = httpx.AsyncClient(transport=TrackingTransport())
    provider = NvidiaChatProvider(
        NvidiaProviderConfig(
            api_key=SecretStr(KEY),
            model=MODEL,
            max_concurrent_requests=2,
            max_retries=0,
        ),
        client=client,
    )
    try:
        await asyncio.gather(
            *(
                provider.complete(
                    ChatRequest(messages=[ChatMessage(role="user", content=str(index))])
                )
                for index in range(6)
            )
        )
    finally:
        await client.aclose()

    assert maximum_active == 2


@pytest.mark.asyncio
async def test_retry_delay_uses_exponential_jitter_and_bounded_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = NvidiaProviderConfig(api_key=SecretStr(KEY), model=MODEL)
    provider = NvidiaChatProvider(config)

    def max_jitter(lower: float, upper: float) -> float:
        return upper

    monkeypatch.setattr("finrag_core.providers.nvidia.random.uniform", max_jitter)
    try:
        assert provider._retry_delay(2) == provider.config.retry_base_seconds * 4
        assert provider._retry_delay(0, "120") == provider.config.retry_max_delay_seconds
        assert provider._retry_after_seconds("NaN", maximum=8) is None
    finally:
        await provider.aclose()


def test_provider_config_rejects_empty_key_and_non_https_urls() -> None:
    with pytest.raises(ValidationError):
        NvidiaProviderConfig(api_key=SecretStr(""), model=MODEL)
    with pytest.raises(ValidationError):
        NvidiaProviderConfig(
            api_key=SecretStr(KEY),
            base_url="http://provider.invalid/v1",
            model=MODEL,
        )
    with pytest.raises(ValidationError):
        NvidiaProviderConfig(
            api_key=SecretStr(KEY),
            model=MODEL,
            secondary_model="secondary-only",
        )
    with pytest.raises(ValidationError):
        NvidiaProviderConfig(
            api_key=SecretStr(KEY),
            model="invalid model id",
        )


@pytest.mark.asyncio
async def test_connection_failure_is_normalized_without_transport_details() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"request failed with {KEY}", request=request)

    provider, client = _create_provider(fail)
    try:
        with pytest.raises(ProviderConnectionError) as caught:
            await provider.complete(
                ChatRequest(messages=[ChatMessage(role="user", content="Question")])
            )
    finally:
        await client.aclose()

    assert KEY not in str(caught.value)


@pytest.mark.asyncio
async def test_health_check_reports_configured_model_without_credentials() -> None:
    provider, client = _create_provider(
        lambda _: httpx.Response(200, json={"data": [{"id": MODEL}]})
    )
    try:
        health = await provider.health_check()
    finally:
        await client.aclose()

    assert health.configured is True
    assert health.healthy is True
    assert health.model == MODEL
    assert KEY not in health.model_dump_json()


@pytest.mark.asyncio
async def test_registry_health_reports_missing_provider_without_failing() -> None:
    health = await ProviderRegistry().health_check("nvidia")

    assert health.configured is False
    assert health.healthy is False
    assert health.error_code == "provider_not_configured"


@pytest.mark.asyncio
async def test_health_check_normalizes_invalid_model_catalog() -> None:
    provider, client = _create_provider(lambda _: httpx.Response(200, json={"data": {}}))
    try:
        health = await provider.health_check()
    finally:
        await client.aclose()

    assert health.healthy is False
    assert health.error_code == "provider_invalid_response"


@pytest.mark.asyncio
async def test_live_nvidia_completion_is_opt_in() -> None:
    key = os.getenv("NVIDIA_PRIMARY_API_KEY", "").strip()
    model = os.getenv("NVIDIA_PRIMARY_MODEL", "").strip()
    if os.getenv("FINRAG_RUN_NVIDIA_LIVE") != "1" or not key or not model:
        pytest.skip(
            "Set FINRAG_RUN_NVIDIA_LIVE=1, NVIDIA_PRIMARY_API_KEY, and NVIDIA_PRIMARY_MODEL to enable"
        )
    config = NvidiaProviderConfig(
        api_key=SecretStr(key),
        secondary_api_key=SecretStr(os.environ["NVIDIA_SECONDARY_API_KEY"])
        if os.getenv("NVIDIA_SECONDARY_API_KEY")
        else None,
        model=model,
        secondary_model=os.getenv("NVIDIA_SECONDARY_MODEL") or None,
        base_url=os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
        timeout_seconds=float(os.getenv("NVIDIA_TIMEOUT_SECONDS", "60")),
        connect_timeout_seconds=float(os.getenv("NVIDIA_CONNECT_TIMEOUT_SECONDS", "10")),
        read_timeout_seconds=float(os.getenv("NVIDIA_READ_TIMEOUT_SECONDS", "180")),
        max_retries=int(os.getenv("NVIDIA_MAX_RETRIES", "2")),
        max_concurrent_requests=int(os.getenv("NVIDIA_MAX_CONCURRENT_REQUESTS", "4")),
    )
    provider = NvidiaChatProvider(config)
    try:
        result = await provider.complete(
            ChatRequest(
                messages=[ChatMessage(role="user", content="Reply with the word ready.")],
                max_tokens=8,
            )
        )
    finally:
        await provider.aclose()
    assert result.choices[0].message.content


@pytest.mark.asyncio
async def test_live_nvidia_stream_is_opt_in() -> None:
    key = os.getenv("NVIDIA_PRIMARY_API_KEY", "").strip()
    model = os.getenv("NVIDIA_PRIMARY_MODEL", "").strip()
    if os.getenv("FINRAG_RUN_NVIDIA_LIVE") != "1" or not key or not model:
        pytest.skip(
            "Set FINRAG_RUN_NVIDIA_LIVE=1, NVIDIA_PRIMARY_API_KEY, and NVIDIA_PRIMARY_MODEL to enable"
        )
    config = NvidiaProviderConfig(
        api_key=SecretStr(key),
        secondary_api_key=SecretStr(os.environ["NVIDIA_SECONDARY_API_KEY"])
        if os.getenv("NVIDIA_SECONDARY_API_KEY")
        else None,
        model=model,
        secondary_model=os.getenv("NVIDIA_SECONDARY_MODEL") or None,
        base_url=os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
        timeout_seconds=float(os.getenv("NVIDIA_TIMEOUT_SECONDS", "60")),
        connect_timeout_seconds=float(os.getenv("NVIDIA_CONNECT_TIMEOUT_SECONDS", "10")),
        read_timeout_seconds=float(os.getenv("NVIDIA_READ_TIMEOUT_SECONDS", "180")),
        max_retries=0,
        max_concurrent_requests=int(os.getenv("NVIDIA_MAX_CONCURRENT_REQUESTS", "4")),
    )
    provider = NvidiaChatProvider(config)
    try:
        streamed = [
            event
            async for event in provider.stream(
                ChatRequest(
                    messages=[ChatMessage(role="user", content="Reply with the word ready.")],
                    max_tokens=8,
                )
            )
        ]
    finally:
        await provider.aclose()
    assert streamed and streamed[-1].done
