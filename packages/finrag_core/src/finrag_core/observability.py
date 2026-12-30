"""Privacy-safe correlation context, traces, and low-cardinality metrics."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Protocol

from opentelemetry import metrics, trace

logger = logging.getLogger(__name__)
_correlation_id: ContextVar[str | None] = ContextVar("finrag_correlation_id", default=None)
_usage_recorder: ContextVar[Callable[[ModelUsageObservation], Awaitable[None] | None] | None] = (
    ContextVar("finrag_usage_recorder", default=None)
)
_tracer = trace.get_tracer("finrag")
_meter = metrics.get_meter("finrag")

_http_requests = _meter.create_counter("finrag.http.server.requests")
_http_duration = _meter.create_histogram("finrag.http.server.duration", unit="ms")
_model_requests = _meter.create_counter("finrag.model.requests")
_model_duration = _meter.create_histogram("finrag.model.response.duration", unit="ms")
_model_tokens = _meter.create_counter("finrag.model.tokens")
_tool_calls = _meter.create_counter("finrag.tool.calls")
_tool_duration = _meter.create_histogram("finrag.tool.duration", unit="ms")
_document_jobs = _meter.create_counter("finrag.document.jobs")
_document_duration = _meter.create_histogram("finrag.document.job.duration", unit="ms")


@dataclass(frozen=True)
class ModelUsageObservation:
    provider: str
    model: str
    request_id: str | None
    latency_ms: float
    input_tokens: int
    output_tokens: int


class TelemetryProvider(Protocol):
    def force_flush(self) -> bool: ...

    def shutdown(self) -> None: ...


def current_correlation_id() -> str | None:
    return _correlation_id.get()


def set_correlation_id(value: str) -> Token[str | None]:
    return _correlation_id.set(value)


def reset_correlation_id(token: Token[str | None]) -> None:
    _correlation_id.reset(token)


def tracer():
    return _tracer


def bind_model_usage_recorder(
    recorder: Callable[[ModelUsageObservation], Awaitable[None] | None],
) -> Token[Callable[[ModelUsageObservation], Awaitable[None] | None] | None]:
    return _usage_recorder.set(recorder)


def reset_model_usage_recorder(
    token: Token[Callable[[ModelUsageObservation], Awaitable[None] | None] | None],
) -> None:
    _usage_recorder.reset(token)


async def record_model_usage(observation: ModelUsageObservation) -> None:
    recorder = _usage_recorder.get()
    if recorder is None:
        return
    result = recorder(observation)
    if result is not None:
        await result


def record_http_request(*, method: str, route: str, status_code: int, duration_ms: float) -> None:
    attributes: dict[str, str | int] = {
        "http.request.method": method,
        "http.route": route,
        "http.response.status_code": status_code,
    }
    _http_requests.add(1, attributes)
    _http_duration.record(max(duration_ms, 0.0), attributes)


def record_model_request(
    *,
    provider: str,
    model: str,
    duration_ms: float,
    success: bool,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> None:
    attributes: dict[str, str] = {
        "provider": provider,
        "model": model,
        "status": "ok" if success else "error",
    }
    _model_requests.add(1, attributes)
    _model_duration.record(max(duration_ms, 0.0), attributes)
    if input_tokens:
        _model_tokens.add(input_tokens, {"provider": provider, "model": model, "type": "input"})
    if output_tokens:
        _model_tokens.add(output_tokens, {"provider": provider, "model": model, "type": "output"})


def record_tool_call(*, tool_name: str, duration_ms: float, success: bool) -> None:
    attributes: dict[str, str] = {"tool.name": tool_name, "status": "ok" if success else "error"}
    _tool_calls.add(1, attributes)
    _tool_duration.record(max(duration_ms, 0.0), attributes)


def record_document_job(*, job_type: str, duration_ms: float, success: bool) -> None:
    attributes: dict[str, str] = {"job.type": job_type, "status": "ok" if success else "error"}
    _document_jobs.add(1, attributes)
    _document_duration.record(max(duration_ms, 0.0), attributes)


@dataclass
class TelemetryRuntime:
    """Owns the configured exporters for one service process."""

    tracer_provider: TelemetryProvider
    meter_provider: TelemetryProvider

    def shutdown(self) -> None:
        self.meter_provider.force_flush()
        self.tracer_provider.force_flush()
        self.meter_provider.shutdown()
        self.tracer_provider.shutdown()


_telemetry_runtime: TelemetryRuntime | None = None


def configure_telemetry(
    *,
    service_name: str,
    endpoint: str | None,
) -> TelemetryRuntime | None:
    """Configure OTLP over HTTP only when explicitly given a collector endpoint."""
    global _telemetry_runtime
    if not endpoint:
        return None
    if _telemetry_runtime is not None:
        return _telemetry_runtime
    try:
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError as error:
        raise RuntimeError(
            "OTLP was configured but the FINRAG observability extra is not installed."
        ) from error

    resource = Resource.create({"service.name": service_name})
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
    )
    metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=f"{endpoint.rstrip('/')}/v1/metrics")
    )
    meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
    trace.set_tracer_provider(tracer_provider)
    metrics.set_meter_provider(meter_provider)
    _telemetry_runtime = TelemetryRuntime(tracer_provider, meter_provider)
    logger.info(
        "otlp_telemetry_configured",
        extra={"event": "otlp_telemetry_configured", "service": service_name},
    )
    return _telemetry_runtime
