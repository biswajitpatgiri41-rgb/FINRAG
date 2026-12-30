# Model Provider Design

The model gateway exposes a provider-neutral completion interface. The first adapter targets the NVIDIA OpenAI-compatible inference API using `httpx`.

Configuration:

- `NVIDIA_API_KEY`: required secret for hosted inference.
- `NVIDIA_BASE_URL`: fixed to the trusted NVIDIA endpoint by default; do not accept arbitrary user-provided URLs without SSRF controls.
- `NVIDIA_MODEL`: exact catalog identifier for the primary MiniMax M3.1 Flash model.
- `NVIDIA_SECONDARY_MODEL`: optional exact catalog identifier for the Nemotron 3.5 Bolt E4B alternate.
- `NVIDIA_TIMEOUT_SECONDS`, `NVIDIA_MAX_RETRIES`, `NVIDIA_MAX_CONCURRENT_REQUESTS`: operational bounds.

`finrag_core.providers` owns typed provider-neutral requests, responses, errors, model selection, structured-output validation, and the asynchronous NVIDIA adapter. The API constructs the adapter only from server-side environment configuration; its authenticated `/api/v1/providers/nvidia/health` endpoint reports configured-model availability without returning credentials. API handlers and future research services use the shared gateway rather than making provider HTTP calls directly.

The adapter bounds timeouts, retries and concurrent requests; retries transient 429/5xx/network failures only within the configured budget. It validates completion and tool-call payloads, parses SSE deltas, and treats a stream without a finish reason and completion marker as incomplete. Provider response bodies and credentials are excluded from normalized exceptions and health output.

Do not hard-code a guessed model identifier. Confirm the exact endpoint slug and current tool-calling/structured-output support in the NVIDIA catalog before enabling the live integration. Free/trial endpoint quotas and availability can change. Live tests require `FINRAG_RUN_NVIDIA_LIVE=1` in addition to a configured `NVIDIA_API_KEY` and `NVIDIA_MODEL`; ordinary tests use mocked HTTP responses.

Never expose the API key to the browser, MCP clients, prompts, logs or telemetry.

Mocked contract tests cover success, normalized provider errors, tool calls,
usage and incomplete streams. No `NVIDIA_API_KEY` or `NVIDIA_MODEL` was
configured during Phase 15 validation, so live authentication, model
availability, throughput, provider latency and model-specific feature support
are NOT VERIFIED. The model-pricing catalog is empty until an operator supplies
verified, timestamped pricing metadata.
