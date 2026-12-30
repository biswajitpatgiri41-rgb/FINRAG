"""Provider-neutral, credential-safe error types."""


class ProviderError(RuntimeError):
    code = "provider_error"

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        model: str | None = None,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.model = model
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds


class ProviderConfigurationError(ProviderError):
    code = "provider_not_configured"


class ProviderAuthenticationError(ProviderError):
    code = "provider_authentication_failed"


class ProviderBadRequestError(ProviderError):
    code = "provider_bad_request"


class ProviderRateLimitError(ProviderError):
    code = "provider_rate_limited"


class ProviderUnavailableError(ProviderError):
    code = "provider_unavailable"


class ProviderRequestError(ProviderError):
    code = "provider_request_failed"


class ProviderTimeoutError(ProviderError):
    code = "provider_timeout"


class ProviderConnectionError(ProviderError):
    code = "provider_connection_failed"


class ProviderResponseError(ProviderError):
    code = "provider_invalid_response"


class ProviderIncompleteStreamError(ProviderResponseError):
    code = "provider_incomplete_stream"


class ProviderNotFoundError(ProviderError):
    code = "provider_not_found"
