"""NVIDIA OpenAI-compatible chat completions adapter."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from .base import (
    ChatChoice,
    ChatCompletion,
    ChatMessage,
    ChatRequest,
    ChatStreamChoice,
    ChatStreamEvent,
    ProviderHealth,
    TokenUsage,
    ToolCall,
    ToolCallDelta,
)
from .errors import (
    ProviderAuthenticationError,
    ProviderBadRequestError,
    ProviderConfigurationError,
    ProviderConnectionError,
    ProviderError,
    ProviderIncompleteStreamError,
    ProviderRateLimitError,
    ProviderRequestError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
MAX_MODEL_NAME_LENGTH = 256


class NvidiaSettings(Protocol):
    nvidia_api_key: SecretStr | None
    nvidia_base_url: str
    nvidia_model: str | None
    nvidia_secondary_model: str | None
    nvidia_timeout_seconds: float
    nvidia_max_retries: int
    nvidia_max_concurrent_requests: int


class NvidiaProviderConfig(BaseModel):
    api_key: SecretStr
    base_url: str = DEFAULT_NVIDIA_BASE_URL
    model: str
    secondary_model: str | None = None
    timeout_seconds: float = Field(default=60, gt=0, le=300)
    max_retries: int = Field(default=2, ge=0, le=5)
    max_concurrent_requests: int = Field(default=4, ge=1, le=128)
    retry_base_seconds: float = Field(default=0.25, ge=0, le=5)
    retry_max_delay_seconds: float = Field(default=8, ge=0, le=30)

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    @field_validator("api_key")
    @classmethod
    def require_api_key(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("NVIDIA_API_KEY must not be empty")
        return value

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("NVIDIA_BASE_URL must be an HTTPS URL without user info or query")
        return value.rstrip("/")

    @field_validator("model", "secondary_model")
    @classmethod
    def validate_model_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized or len(normalized) > MAX_MODEL_NAME_LENGTH:
            raise ValueError("Configured model names must be non-empty and at most 256 characters")
        return normalized

    @classmethod
    def from_settings(cls, settings: NvidiaSettings) -> "NvidiaProviderConfig":
        if settings.nvidia_api_key is None or settings.nvidia_model is None:
            raise ProviderConfigurationError(
                "NVIDIA provider requires an API key and configured model",
                provider="nvidia",
            )
        return cls(
            api_key=settings.nvidia_api_key,
            base_url=settings.nvidia_base_url,
            model=settings.nvidia_model,
            secondary_model=settings.nvidia_secondary_model,
            timeout_seconds=settings.nvidia_timeout_seconds,
            max_retries=settings.nvidia_max_retries,
            max_concurrent_requests=settings.nvidia_max_concurrent_requests,
        )


class NvidiaChatProvider:
    provider_name = "nvidia"

    def __init__(
        self,
        config: NvidiaProviderConfig,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.config = config
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(config.timeout_seconds),
            follow_redirects=False,
        )
        self._semaphore = asyncio.Semaphore(config.max_concurrent_requests)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _selected_model(self, requested_model: str | None) -> str:
        model = requested_model or self.config.model
        if model not in {self.config.model, self.config.secondary_model}:
            raise ProviderConfigurationError(
                "Requested model is not configured for this provider",
                provider=self.provider_name,
                model=model,
            )
        return model

    def _headers(self, *, stream: bool = False) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.config.api_key.get_secret_value()}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
        }

    @staticmethod
    def _message_payload(message: ChatMessage) -> dict[str, object]:
        payload: dict[str, object] = {"role": message.role}
        if message.content is not None:
            payload["content"] = message.content
        if message.name is not None:
            payload["name"] = message.name
        if message.tool_call_id is not None:
            payload["tool_call_id"] = message.tool_call_id
        if message.tool_calls is not None:
            payload["tool_calls"] = [
                {
                    "id": call.id,
                    "type": call.type,
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments, separators=(",", ":")),
                    },
                }
                for call in message.tool_calls
            ]
        return payload

    def _request_payload(
        self, request: ChatRequest, *, model: str, stream: bool = False
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "model": model,
            "messages": [self._message_payload(message) for message in request.messages],
        }
        for field in ("temperature", "top_p", "max_tokens", "stop", "tool_choice", "user"):
            value = getattr(request, field)
            if value is not None:
                payload[field] = value
        if request.tools is not None:
            payload["tools"] = [tool.model_dump(exclude_none=True) for tool in request.tools]
        if request.response_format is not None:
            payload["response_format"] = request.response_format.model_dump()
        if stream:
            payload["stream"] = True
            payload["stream_options"] = {"include_usage": True}
        return payload

    @staticmethod
    def _retry_after_seconds(value: str | None, *, maximum: float) -> float | None:
        if value is None:
            return None
        try:
            seconds = float(value)
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(value)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                seconds = (retry_at.astimezone(UTC) - datetime.now(UTC)).total_seconds()
            except (TypeError, ValueError, OverflowError):
                return None
        return min(max(seconds, 0), maximum)

    def _retry_delay(self, attempt: int, retry_after: str | None = None) -> float:
        maximum = self.config.retry_max_delay_seconds
        server_delay = self._retry_after_seconds(retry_after, maximum=maximum)
        if server_delay is not None:
            return server_delay
        return min(self.config.retry_base_seconds * (2**attempt), maximum)

    def _http_error(self, response: httpx.Response, model: str) -> ProviderError:
        status_code = response.status_code
        retry_after = self._retry_after_seconds(
            response.headers.get("Retry-After"),
            maximum=self.config.retry_max_delay_seconds,
        )
        if status_code in (401, 403):
            return ProviderAuthenticationError(
                "NVIDIA rejected the configured credentials",
                provider=self.provider_name,
                model=model,
                status_code=status_code,
                retry_after_seconds=retry_after,
            )
        if status_code == 400 or status_code == 422:
            return ProviderBadRequestError(
                "NVIDIA rejected the request",
                provider=self.provider_name,
                model=model,
                status_code=status_code,
                retry_after_seconds=retry_after,
            )
        if status_code == 429:
            return ProviderRateLimitError(
                "NVIDIA rate limit exceeded",
                provider=self.provider_name,
                model=model,
                status_code=status_code,
                retry_after_seconds=retry_after,
            )
        if status_code >= 500:
            return ProviderUnavailableError(
                "NVIDIA service is unavailable",
                provider=self.provider_name,
                model=model,
                status_code=status_code,
                retry_after_seconds=retry_after,
            )
        return ProviderRequestError(
            "NVIDIA request failed",
            provider=self.provider_name,
            model=model,
            status_code=status_code,
            retry_after_seconds=retry_after,
        )

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        model: str,
        payload: dict[str, object] | None = None,
    ) -> tuple[dict[str, object], float]:
        url = f"{self.config.base_url}{path}"
        started = time.perf_counter()
        for attempt in range(self.config.max_retries + 1):
            try:
                async with self._semaphore:
                    response = await self._client.request(
                        method,
                        url,
                        headers=self._headers(),
                        json=payload,
                    )
            except httpx.TimeoutException as exc:
                if attempt < self.config.max_retries:
                    await asyncio.sleep(self._retry_delay(attempt))
                    continue
                raise ProviderTimeoutError(
                    "NVIDIA request timed out", provider=self.provider_name, model=model
                ) from exc
            except httpx.RequestError as exc:
                if attempt < self.config.max_retries:
                    await asyncio.sleep(self._retry_delay(attempt))
                    continue
                raise ProviderConnectionError(
                    "Could not connect to NVIDIA", provider=self.provider_name, model=model
                ) from exc

            if (response.status_code == 429 or response.status_code >= 500) and (
                attempt < self.config.max_retries
            ):
                await asyncio.sleep(
                    self._retry_delay(
                        attempt,
                        response.headers.get("Retry-After"),
                    )
                )
                continue
            if not response.is_success:
                raise self._http_error(response, model)
            try:
                body = response.json()
            except ValueError as exc:
                raise ProviderResponseError(
                    "NVIDIA returned invalid JSON",
                    provider=self.provider_name,
                    model=model,
                    status_code=response.status_code,
                ) from exc
            if not isinstance(body, dict):
                raise ProviderResponseError(
                    "NVIDIA returned an invalid response shape",
                    provider=self.provider_name,
                    model=model,
                    status_code=response.status_code,
                )
            return body, (time.perf_counter() - started) * 1000

        raise ProviderRequestError(
            "NVIDIA request exhausted its retry budget",
            provider=self.provider_name,
            model=model,
        )

    @staticmethod
    def _parse_usage(raw_usage: object, model: str) -> TokenUsage | None:
        if raw_usage is None:
            return None
        if not isinstance(raw_usage, dict):
            raise ProviderResponseError(
                "NVIDIA returned invalid token usage",
                provider="nvidia",
                model=model,
            )
        try:
            return TokenUsage.model_validate(raw_usage)
        except ValidationError as exc:
            raise ProviderResponseError(
                "NVIDIA returned invalid token usage",
                provider="nvidia",
                model=model,
            ) from exc

    @staticmethod
    def _parse_tool_calls(raw_calls: object, model: str) -> list[ToolCall] | None:
        if raw_calls is None:
            return None
        if not isinstance(raw_calls, list):
            raise ProviderResponseError(
                "NVIDIA returned invalid tool calls", provider="nvidia", model=model
            )
        parsed: list[ToolCall] = []
        for raw_call in raw_calls:
            if not isinstance(raw_call, dict):
                raise ProviderResponseError(
                    "NVIDIA returned invalid tool calls", provider="nvidia", model=model
                )
            function = raw_call.get("function")
            if not isinstance(function, dict):
                raise ProviderResponseError(
                    "NVIDIA returned an invalid tool function", provider="nvidia", model=model
                )
            raw_arguments = function.get("arguments", "{}")
            try:
                arguments = (
                    json.loads(raw_arguments) if isinstance(raw_arguments, str) else raw_arguments
                )
                if not isinstance(arguments, dict):
                    raise TypeError("Tool arguments must be a JSON object")
                parsed.append(
                    ToolCall(
                        id=raw_call.get("id", ""),
                        type=raw_call.get("type", "function"),
                        name=function.get("name", ""),
                        arguments=arguments,
                    )
                )
            except (ValueError, TypeError, ValidationError) as exc:
                raise ProviderResponseError(
                    "NVIDIA returned invalid JSON in tool arguments",
                    provider="nvidia",
                    model=model,
                ) from exc
        return parsed

    def _parse_completion(
        self, body: dict[str, object], *, model: str, latency_ms: float
    ) -> ChatCompletion:
        try:
            request_id = body.get("id")
            response_model = body.get("model")
            raw_choices = body.get("choices")
            if not isinstance(request_id, str) or not request_id:
                raise ValueError("Missing completion ID")
            if not isinstance(response_model, str) or not response_model:
                response_model = model
            if not isinstance(raw_choices, list) or not raw_choices:
                raise ValueError("Missing completion choices")
            choices: list[ChatChoice] = []
            for raw_choice in raw_choices:
                if not isinstance(raw_choice, dict):
                    raise TypeError("Invalid completion choice")
                raw_message = raw_choice.get("message")
                if not isinstance(raw_message, dict):
                    raise TypeError("Missing completion message")
                parsed_message = ChatMessage(
                    role=raw_message.get("role", "assistant"),
                    content=raw_message.get("content"),
                    tool_calls=self._parse_tool_calls(raw_message.get("tool_calls"), model),
                )
                choices.append(
                    ChatChoice(
                        index=raw_choice.get("index", 0),
                        message=parsed_message,
                        finish_reason=raw_choice.get("finish_reason"),
                    )
                )
            return ChatCompletion(
                request_id=request_id,
                provider=self.provider_name,
                model=response_model,
                choices=choices,
                usage=self._parse_usage(body.get("usage"), model),
                latency_ms=latency_ms,
            )
        except ProviderResponseError:
            raise
        except (ValidationError, TypeError, ValueError) as exc:
            raise ProviderResponseError(
                "NVIDIA returned a malformed chat completion",
                provider=self.provider_name,
                model=model,
            ) from exc

    async def complete(self, request: ChatRequest) -> ChatCompletion:
        model = self._selected_model(request.model)
        payload = self._request_payload(request, model=model)
        body, latency_ms = await self._request_json(
            "POST",
            "/chat/completions",
            model=model,
            payload=payload,
        )
        return self._parse_completion(body, model=model, latency_ms=latency_ms)

    @staticmethod
    def _parse_stream_chunk(
        body: object, *, model: str, provider: str
    ) -> tuple[ChatStreamEvent, bool]:
        if not isinstance(body, dict):
            raise ProviderResponseError(
                "NVIDIA returned an invalid streaming response",
                provider=provider,
                model=model,
            )
        if body.get("error") is not None:
            raise ProviderResponseError(
                "NVIDIA returned a streaming error",
                provider=provider,
                model=model,
            )
        raw_choices = body.get("choices", [])
        if not isinstance(raw_choices, list):
            raise ProviderResponseError(
                "NVIDIA returned invalid streaming choices",
                provider=provider,
                model=model,
            )
        try:
            choices: list[ChatStreamChoice] = []
            has_finish_reason = False
            for raw_choice in raw_choices:
                if not isinstance(raw_choice, dict):
                    raise TypeError("Invalid stream choice")
                raw_delta = raw_choice.get("delta") or {}
                if not isinstance(raw_delta, dict):
                    raise TypeError("Invalid stream delta")
                raw_tool_calls = raw_delta.get("tool_calls") or []
                if not isinstance(raw_tool_calls, list):
                    raise TypeError("Invalid tool-call delta")
                tool_calls: list[ToolCallDelta] = []
                for raw_tool in raw_tool_calls:
                    if not isinstance(raw_tool, dict):
                        raise TypeError("Invalid tool-call delta")
                    function = raw_tool.get("function") or {}
                    if not isinstance(function, dict):
                        raise TypeError("Invalid function delta")
                    tool_calls.append(
                        ToolCallDelta(
                            index=raw_tool.get("index", 0),
                            id=raw_tool.get("id"),
                            name=function.get("name"),
                            arguments_fragment=function.get("arguments"),
                        )
                    )
                finish_reason = raw_choice.get("finish_reason")
                has_finish_reason = has_finish_reason or finish_reason is not None
                choices.append(
                    ChatStreamChoice(
                        index=raw_choice.get("index", 0),
                        role=raw_delta.get("role"),
                        content=raw_delta.get("content"),
                        tool_calls=tool_calls,
                        finish_reason=finish_reason,
                    )
                )
            request_id = body.get("id")
            response_model = body.get("model")
            return (
                ChatStreamEvent(
                    request_id=request_id if isinstance(request_id, str) else None,
                    provider=provider,
                    model=response_model if isinstance(response_model, str) else model,
                    choices=choices,
                    usage=NvidiaChatProvider._parse_usage(body.get("usage"), model),
                ),
                has_finish_reason,
            )
        except ProviderResponseError:
            raise
        except (ValidationError, TypeError, ValueError) as exc:
            raise ProviderResponseError(
                "NVIDIA returned a malformed streaming chunk",
                provider=provider,
                model=model,
            ) from exc

    @staticmethod
    async def _sse_payloads(lines: AsyncIterator[str]) -> AsyncIterator[str]:
        data_lines: list[str] = []
        async for line in lines:
            if line == "":
                if data_lines:
                    yield "\n".join(data_lines)
                    data_lines.clear()
            elif line.startswith(":"):
                continue
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            yield "\n".join(data_lines)

    async def stream(self, request: ChatRequest) -> AsyncIterator[ChatStreamEvent]:
        model = self._selected_model(request.model)
        payload = self._request_payload(request, model=model, stream=True)
        url = f"{self.config.base_url}/chat/completions"
        started = time.perf_counter()

        for attempt in range(self.config.max_retries + 1):
            emitted = False
            has_finish_reason = False
            request_id: str | None = None
            response_model = model
            try:
                async with (
                    self._semaphore,
                    self._client.stream(
                        "POST",
                        url,
                        headers=self._headers(stream=True),
                        json=payload,
                    ) as response,
                ):
                    if (response.status_code == 429 or response.status_code >= 500) and (
                        attempt < self.config.max_retries
                    ):
                        await asyncio.sleep(
                            self._retry_delay(
                                attempt,
                                response.headers.get("Retry-After"),
                            )
                        )
                        continue
                    if not response.is_success:
                        raise self._http_error(response, model)

                    async for data in self._sse_payloads(response.aiter_lines()):
                        if data == "[DONE]":
                            if not has_finish_reason:
                                raise ProviderIncompleteStreamError(
                                    "NVIDIA stream ended without a finish reason",
                                    provider=self.provider_name,
                                    model=model,
                                )
                            yield ChatStreamEvent(
                                request_id=request_id,
                                provider=self.provider_name,
                                model=response_model,
                                choices=[],
                                done=True,
                                latency_ms=(time.perf_counter() - started) * 1000,
                            )
                            return
                        try:
                            raw_chunk = json.loads(data)
                        except ValueError as exc:
                            raise ProviderResponseError(
                                "NVIDIA returned invalid JSON in a stream",
                                provider=self.provider_name,
                                model=model,
                            ) from exc
                        event, finished = self._parse_stream_chunk(
                            raw_chunk,
                            model=model,
                            provider=self.provider_name,
                        )
                        request_id = event.request_id or request_id
                        response_model = event.model or response_model
                        has_finish_reason = has_finish_reason or finished
                        emitted = emitted or bool(event.choices)
                        yield event
                raise ProviderIncompleteStreamError(
                    "NVIDIA stream ended before its completion marker",
                    provider=self.provider_name,
                    model=model,
                )
            except httpx.TimeoutException as exc:
                if emitted:
                    raise ProviderIncompleteStreamError(
                        "NVIDIA stream timed out before completion",
                        provider=self.provider_name,
                        model=model,
                    ) from exc
                if attempt < self.config.max_retries:
                    await asyncio.sleep(self._retry_delay(attempt))
                    continue
                raise ProviderTimeoutError(
                    "NVIDIA stream timed out", provider=self.provider_name, model=model
                ) from exc
            except httpx.RequestError as exc:
                if emitted:
                    raise ProviderIncompleteStreamError(
                        "NVIDIA stream disconnected before completion",
                        provider=self.provider_name,
                        model=model,
                    ) from exc
                if attempt < self.config.max_retries:
                    await asyncio.sleep(self._retry_delay(attempt))
                    continue
                raise ProviderConnectionError(
                    "Could not connect to NVIDIA", provider=self.provider_name, model=model
                ) from exc

        raise ProviderRequestError(
            "NVIDIA stream exhausted its retry budget",
            provider=self.provider_name,
            model=model,
        )

    async def health_check(self) -> ProviderHealth:
        model = self.config.model
        started = time.perf_counter()
        try:
            body, _ = await self._request_json("GET", "/models", model=model)
            raw_models = body.get("data")
            if not isinstance(raw_models, list):
                raise ProviderResponseError(
                    "NVIDIA returned an invalid model catalog",
                    provider=self.provider_name,
                    model=model,
                )
            model_ids = {
                item.get("id")
                for item in raw_models
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
            model_available = model in model_ids
            return ProviderHealth(
                provider=self.provider_name,
                configured=True,
                healthy=model_available,
                model=model,
                latency_ms=(time.perf_counter() - started) * 1000,
                error_code=None if model_available else "model_unavailable",
                checked_at=datetime.now(UTC),
            )
        except ProviderError as exc:
            return ProviderHealth(
                provider=self.provider_name,
                configured=True,
                healthy=False,
                model=model,
                latency_ms=(time.perf_counter() - started) * 1000,
                error_code=exc.code,
                checked_at=datetime.now(UTC),
            )
