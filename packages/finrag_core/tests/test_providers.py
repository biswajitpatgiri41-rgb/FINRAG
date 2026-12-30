import json
import os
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


def _create_provider(
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    max_retries: int = 0,
) -> tuple[NvidiaChatProvider, httpx.AsyncClient]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    config = NvidiaProviderConfig(
        api_key=SecretStr(KEY),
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
            ChatRequest(messages=[ChatMessage(role="user", content="Question")])
        )
    finally:
        await client.aclose()

    assert result.request_id == "request-123"
    assert result.provider == "nvidia"
    assert result.model == MODEL
    assert result.usage is not None and result.usage.total_tokens == 10
    assert result.latency_ms >= 0
    assert seen[0].headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(seen[0].content)["model"] == MODEL
    assert KEY not in result.model_dump_json()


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
                ChatRequest(messages=[ChatMessage(role="user", content="Question")])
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


def test_provider_config_rejects_empty_key_and_non_https_urls() -> None:
    with pytest.raises(ValidationError):
        NvidiaProviderConfig(api_key=SecretStr(""), model=MODEL)
    with pytest.raises(ValidationError):
        NvidiaProviderConfig(
            api_key=SecretStr(KEY),
            base_url="http://provider.invalid/v1",
            model=MODEL,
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
    key = os.getenv("NVIDIA_API_KEY", "").strip()
    model = os.getenv("NVIDIA_MODEL", "").strip()
    if os.getenv("FINRAG_RUN_NVIDIA_LIVE") != "1" or not key or not model:
        pytest.skip("Set FINRAG_RUN_NVIDIA_LIVE=1, NVIDIA_API_KEY, and NVIDIA_MODEL to enable")
    config = NvidiaProviderConfig(
        api_key=SecretStr(key),
        model=model,
        base_url=os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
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
