# Model Provider Design

The model gateway exposes a provider-neutral completion interface. The first adapter targets the NVIDIA OpenAI-compatible inference API using `httpx`.

Configuration:

- `NVIDIA_PRIMARY_API_KEY`: required secret for the primary hosted chat model.
- `NVIDIA_PRIMARY_MODEL`: exact NVIDIA catalog identifier for the primary model; currently `qwen/qwen4-35b-a3b`.
- `NVIDIA_SECONDARY_API_KEY` and `NVIDIA_SECONDARY_MODEL`: optional paired settings for an explicitly selected, separately keyed model. The gateway never switches models after a provider error.
- `NVIDIA_BASE_URL`: NVIDIA OpenAI-compatible endpoint, `https://integrate.api.nvidia.com/v1`; do not accept arbitrary user-provided URLs without SSRF controls.
- `NVIDIA_TIMEOUT_SECONDS`: base HTTP timeout; `NVIDIA_CONNECT_TIMEOUT_SECONDS` and `NVIDIA_READ_TIMEOUT_SECONDS` independently bound connection setup and response/stream inactivity.
- `NVIDIA_MAX_RETRIES`, `NVIDIA_MAX_CONCURRENT_REQUESTS`: bounded transient retry budget and per-provider concurrency limit.

`finrag_core.providers` owns typed provider-neutral requests, responses, errors, model selection, structured-output validation, and the asynchronous NVIDIA adapter. The API constructs the adapter only from server-side environment configuration; its authenticated `/api/v1/providers/nvidia/health` endpoint reports configured-model availability without returning credentials. API handlers and future research services use the shared gateway rather than making provider HTTP calls directly.

The adapter bounds timeouts, retries and concurrent requests; retries transient 408/429/5xx and network failures only within the configured budget, using exponential backoff with jitter and capped `Retry-After`. Authentication, invalid requests and unsupported models are not retried. It validates configured model IDs, isolates primary/secondary keys, validates completion and tool-call payloads, parses SSE data/error events, and treats a stream without a finish reason and completion marker as incomplete. Provider response bodies and credentials are excluded from normalized exceptions and health output.

Do not hard-code a guessed model identifier. Confirm the exact endpoint slug and current tool-calling/structured-output support in the NVIDIA catalog before enabling the live integration. Free/trial endpoint quotas and availability can change. Live tests require `FINRAG_RUN_NVIDIA_LIVE=1` in addition to a configured `NVIDIA_PRIMARY_API_KEY` and `NVIDIA_PRIMARY_MODEL`; ordinary tests use mocked HTTP responses.

Never expose the API key to the browser, MCP clients, prompts, logs or telemetry.

Mocked contract tests cover request format, success, normalized provider
errors, tool calls, usage, timeout/retry behavior, secondary-key isolation and
SSE edge cases. The opt-in live test exercises both completion and streaming;
it must be run with approved credentials before the integration is called
operational. Live authentication, model availability, throughput, provider
latency and model-specific feature support are not established by mocked tests.
The model-pricing catalog is empty until an operator supplies verified,
timestamped pricing metadata.

On 2026-12-31, a live normal completion succeeded once, but a later normal
request timed out before response headers. Live SSE probes also timed out before
headers, both with and without `stream_options.include_usage`; the streaming
test ended as a normalized provider timeout. This is inconsistent live
availability, not proof of a payload-format defect. Do not mark the provider
operational until the NVIDIA endpoint returns repeatable completion and stream
responses.
