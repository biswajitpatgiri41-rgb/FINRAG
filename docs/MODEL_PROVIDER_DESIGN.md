# Model Provider Design

The model gateway exposes a provider-neutral completion interface. The first adapter targets the NVIDIA OpenAI-compatible inference API using `httpx`.

Configuration:

- `NVIDIA_API_KEY`: required secret for hosted inference.
- `NVIDIA_BASE_URL`: fixed to the trusted NVIDIA endpoint by default; do not accept arbitrary user-provided URLs without SSRF controls.
- `NVIDIA_MODEL`: exact model identifier copied from the selected NVIDIA API catalog entry.
- `NVIDIA_TIMEOUT_SECONDS`, `NVIDIA_MAX_RETRIES`, `NVIDIA_MAX_CONCURRENT_REQUESTS`: operational bounds.

Do not hard-code a guessed model identifier. Confirm the exact endpoint slug and current tool-calling/structured-output support in the NVIDIA catalog before enabling the live integration. Free/trial endpoint quotas and availability can change.

Never expose the API key to the browser, MCP clients, prompts, logs or telemetry.
