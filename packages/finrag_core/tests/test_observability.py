import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from finrag_core.logging import JsonLogFormatter
from finrag_core.observability import (
    ModelUsageObservation,
    bind_model_usage_recorder,
    reset_model_usage_recorder,
)
from finrag_core.providers.base import (
    ChatChoice,
    ChatCompletion,
    ChatMessage,
    ChatRequest,
    ChatStreamChoice,
    ChatStreamEvent,
    ProviderHealth,
    TokenUsage,
)
from finrag_core.providers.registry import ModelGateway, ProviderRegistry


class FixtureProvider:
    provider_name = "fixture"

    async def complete(self, request: ChatRequest) -> ChatCompletion:
        return ChatCompletion(
            request_id="provider-request-1",
            provider=self.provider_name,
            model=request.model or "fixture-model",
            choices=[
                ChatChoice(
                    index=0,
                    message=ChatMessage(role="assistant", content="synthetic result"),
                )
            ],
            usage=TokenUsage(prompt_tokens=12, completion_tokens=7, total_tokens=19),
            latency_ms=34.5,
        )

    async def _stream(self) -> AsyncIterator[ChatStreamEvent]:
        yield ChatStreamEvent(
            request_id="provider-request-stream",
            provider=self.provider_name,
            model="fixture-model",
            choices=[ChatStreamChoice(index=0, content="done")],
            usage=TokenUsage(prompt_tokens=8, completion_tokens=2, total_tokens=10),
            done=True,
            latency_ms=22,
        )

    def stream(self, request: ChatRequest) -> AsyncIterator[ChatStreamEvent]:
        del request
        return self._stream()

    async def health_check(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.provider_name,
            configured=True,
            healthy=True,
            model="fixture-model",
            checked_at=datetime.now(UTC),
        )

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_gateway_reports_completion_and_stream_usage_once() -> None:
    observations: list[ModelUsageObservation] = []
    token = bind_model_usage_recorder(observations.append)
    try:
        gateway = ModelGateway(
            ProviderRegistry({"fixture": FixtureProvider()}),
            default_provider="fixture",
        )
        await gateway.complete(ChatRequest(messages=[ChatMessage(role="user", content="private")]))
        events = [
            event
            async for event in gateway.stream(
                ChatRequest(messages=[ChatMessage(role="user", content="private")])
            )
        ]
    finally:
        reset_model_usage_recorder(token)

    assert len(events) == 1
    assert [(item.input_tokens, item.output_tokens) for item in observations] == [(12, 7), (8, 2)]
    assert all(item.provider == "fixture" for item in observations)
    assert all(
        item.request_id is not None and item.request_id.startswith("provider-request")
        for item in observations
    )


def test_json_logging_redacts_credentials_and_email_addresses() -> None:
    record = logging.LogRecord(
        name="finrag.test",
        level=20,
        pathname=__file__,
        lineno=1,
        msg="request for user@example.test used Bearer abcdefghijklmnop and nvapi-1234567890123456",
        args=(),
        exc_info=None,
    )
    payload = json.loads(JsonLogFormatter().format(record))
    assert "user@example.test" not in payload["message"]
    assert "abcdefghijklmnop" not in payload["message"]
    assert "nvapi-" not in payload["message"]
    assert payload["level"] == "info"
