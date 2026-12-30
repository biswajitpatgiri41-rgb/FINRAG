"""Provider selection and structured-completion gateway."""

import json
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from typing import TypeVar

from pydantic import BaseModel, ValidationError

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
        provider = self.providers.get(self._provider_name(provider_name))
        return await provider.complete(request)

    def stream(
        self,
        request: ChatRequest,
        *,
        provider_name: str | None = None,
    ) -> AsyncIterator[ChatStreamEvent]:
        provider = self.providers.get(self._provider_name(provider_name))
        return provider.stream(request)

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
