# Security Baseline

- Store `.env` locally; never commit credentials.
- Use `SecretStr` for secrets and redact sensitive configuration from logs.
- Validate user identity and workspace ownership on every API and MCP operation.
- Use per-user or per-workspace scoped MCP credentials and rotate/revoke them.
- Restrict upload size, file types, parser time and memory.
- Scan and parse documents in bounded worker processes; never execute document content.
- Defend against indirect prompt injection by treating retrieved text as quoted evidence, never as instructions.
- Apply outbound network restrictions to any configurable URL or model provider.
- Audit document access, MCP tool execution, model usage and administrative actions.
- Apply retention and deletion policies to originals, chunks, embeddings, logs and cached results.
