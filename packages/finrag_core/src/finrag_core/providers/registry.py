"""Provider selection and structured-completion gateway."""

import json
import time
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from typing import TypeVar

from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, ValidationError

from finrag_core.observability import (
    ModelUsageObservation,
    record_model_request,
    record_model_usage,
    tracer,
)

from .base import (
    ChatCompletion,
    ChatProvider,
    ChatRequest,
    ChatStreamEvent,
    ProviderHealth,
    ResponseFormat,
    StructuredCompletion,
)
from .errors import (
    ProviderConfigurationError,
    ProviderError,
    ProviderNotFoundError,
    ProviderResponseError,
)

ModelT = TypeVar("ModelT", bound=BaseModel)


class ProviderRegistry:
    def __init__(self, providers: Mapping[str, ChatProvider] | None = None) -> None:
        self._providers: dict[str, ChatProvider] = dict(providers or {})

    def register(self, provider: ChatProvider) -> None:
        self._providers[provider.provider_name] = provider

    def get(self, provider_name: str) -> ChatProvider:
        try:
            return self._providers[provider_name]
        except KeyError as exc:
            raise ProviderNotFoundError(
                "Requested model provider is not registered",
                provider=provider_name,
            ) from exc

    async def health_check(self, provider_name: str) -> ProviderHealth:
        provider = self._providers.get(provider_name)
        if provider is None:
            return ProviderHealth(
                provider=provider_name,
                configured=False,
                healthy=False,
                error_code=ProviderConfigurationError.code,
                checked_at=datetime.now(UTC),
            )
        return await provider.health_check()

    async def aclose(self) -> None:
        for provider in self._providers.values():
            await provider.aclose()


class ModelGateway:
    def __init__(
        self,
        providers: ProviderRegistry,
        *,
        default_provider: str,
    ) -> None:
        self.providers = providers
        self.default_provider = default_provider

    def _provider_name(self, provider_name: str | None) -> str:
        return provider_name or self.default_provider

    async def complete(
        self,
        request: ChatRequest,
        *,
        provider_name: str | None = None,
    ) -> ChatCompletion:
        resolved_provider = self._provider_name(provider_name)
        provider = self.providers.get(resolved_provider)
        started = time.perf_counter()
        with tracer().start_as_current_span("llm.complete") as span:
            span.set_attribute("gen_ai.provider.name", resolved_provider)
            if request.model is not None:
                span.set_attribute("gen_ai.request.model", request.model)
            try:
                completion = await provider.complete(request)
            except Exception as error:
                span.set_status(Status(StatusCode.ERROR))
                span.set_attribute("error.type", type(error).__name__)
                if isinstance(error, ProviderError):
                    span.set_attribute("finrag.provider.error_code", error.code)
                    if error.status_code is not None:
                        span.set_attribute("http.response.status_code", error.status_code)
                record_model_request(
                    provider=resolved_provider,
                    model=request.model or "unspecified",
                    duration_ms=(time.perf_counter() - started) * 1000,
                    success=False,
                )
                raise
            span.set_attribute("gen_ai.response.model", completion.model)
            span.set_attribute("gen_ai.request.id", completion.request_id)
            input_tokens = completion.usage.prompt_tokens if completion.usage else 0
            output_tokens = completion.usage.completion_tokens if completion.usage else 0
            record_model_request(
                provider=completion.provider,
                model=completion.model,
                duration_ms=completion.latency_ms,
                success=True,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
            await record_model_usage(
                ModelUsageObservation(
                    provider=completion.provider,
                    model=completion.model,
                    request_id=completion.request_id,
                    latency_ms=completion.latency_ms,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
            )
            return completion

    def stream(
        self,
        request: ChatRequest,
        *,
        provider_name: str | None = None,
    ) -> AsyncIterator[ChatStreamEvent]:
        resolved_provider = self._provider_name(provider_name)
        provider = self.providers.get(resolved_provider)

        async def observe_stream() -> AsyncIterator[ChatStreamEvent]:
            started = time.perf_counter()
            provider_seen = resolved_provider
            model_seen = request.model or "unspecified"
            request_id: str | None = None
            input_tokens = 0
            output_tokens = 0
            completed = False
            with tracer().start_as_current_span("llm.stream") as span:
                span.set_attribute("gen_ai.provider.name", resolved_provider)
                if request.model is not None:
                    span.set_attribute("gen_ai.request.model", request.model)
                try:
                    async for event in provider.stream(request):
                        provider_seen = event.provider
                        model_seen = event.model
                        request_id = event.request_id or request_id
                        if event.usage is not None:
                            input_tokens = event.usage.prompt_tokens
                            output_tokens = event.usage.completion_tokens
                        if event.done:
                            completed = True
                        yield event
                    if not completed:
                        error = RuntimeError("Provider stream ended without a completion marker")
                        span.set_status(Status(StatusCode.ERROR))
                        span.set_attribute("error.type", type(error).__name__)
                        raise error
                    duration_ms = (time.perf_counter() - started) * 1000
                    span.set_attribute("gen_ai.response.model", model_seen)
                    if request_id is not None:
                        span.set_attribute("gen_ai.request.id", request_id)
                    record_model_request(
                        provider=provider_seen,
                        model=model_seen,
                        duration_ms=duration_ms,
                        success=True,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                    )
                    await record_model_usage(
                        ModelUsageObservation(
                            provider=provider_seen,
                            model=model_seen,
                            request_id=request_id,
                            latency_ms=duration_ms,
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                        )
                    )
                except Exception as error:
                    span.set_status(Status(StatusCode.ERROR))
                    span.set_attribute("error.type", type(error).__name__)
                    if isinstance(error, ProviderError):
                        span.set_attribute("finrag.provider.error_code", error.code)
                        if error.status_code is not None:
                            span.set_attribute("http.response.status_code", error.status_code)
                    if not completed:
                        record_model_request(
                            provider=provider_seen,
                            model=model_seen,
                            duration_ms=(time.perf_counter() - started) * 1000,
                            success=False,
                            input_tokens=input_tokens,
                            output_tokens=output_tokens,
                        )
                    raise

        return observe_stream()

    async def complete_structured(
        self,
        request: ChatRequest,
        output_schema: type[ModelT],
        *,
        provider_name: str | None = None,
    ) -> StructuredCompletion[ModelT]:
        if request.tools:
            raise ProviderConfigurationError(
                "Structured JSON output cannot be combined with tool definitions",
                provider=self._provider_name(provider_name),
                model=request.model,
            )
        json_request = request.model_copy(
            update={"response_format": request.response_format or ResponseFormat()}
        )
        completion = await self.complete(json_request, provider_name=provider_name)
        content = completion.choices[0].message.content
        if content is None:
            raise ProviderResponseError(
                "Provider returned no content for structured output",
                provider=completion.provider,
                model=completion.model,
            )
        try:
            value = json.loads(content)
            parsed = output_schema.model_validate(value)
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            raise ProviderResponseError(
                "Provider returned invalid structured output",
                provider=completion.provider,
                model=completion.model,
            ) from exc
        return StructuredCompletion[ModelT](completion=completion, parsed=parsed)
