# FINRAG MCP Specification

## Status and validation

The server exposes the ten requested typed tools plus legacy aliases and
`verify_citations`. The API injects the shared research registry, orchestrator,
document service, and report job service when those dependencies are configured.
Without retrieval/vector/model configuration, the server returns explicit
service-unavailable errors rather than simulated results.

Local tests use the official Python MCP SDK client and mocked OAuth
introspection. They cover discovery, tool dispatch, workspace denial, scope
denial, issuer/audience/expiry checks, revocation behavior, tool schemas, and
error handling. They do **not** prove interoperability with two independent
external clients or a live identity provider. No OAuth issuer or external MCP
clients were configured for this validation run; deployment acceptance remains
BLOCKED.

## Transport and OAuth

Hosted API transport is the official MCP Python SDK Streamable HTTP endpoint at
`/mcp`. `/mcp/health` is liveness-only and is not evidence that inference or
research works. Local STDIO remains available for development and requires an
explicit `FINRAG_MCP_LOCAL_USER_ID`.

The HTTP server is an OAuth resource server when configured; it is **not** an
authorization server. It delegates OAuth 2.1 authorization-code/PKCE, user
consent, client registration, token issuance, and revocation to an operator
managed issuer. The issuer must support RFC 7662 token introspection and the
MCP authorization discovery requirements. FINRAG serves OAuth Protected
Resource Metadata at the RFC 9728 well-known path derived from the configured
resource URI. For `https://api.example.com/mcp`, that path is
`/.well-known/oauth-protected-resource/mcp`; unauthorized requests return a
`WWW-Authenticate` challenge with that `resource_metadata` URL and the minimum
`finrag:documents:read` scope.

Configure these server-side values together:

- `FINRAG_MCP_OAUTH_ISSUER`: external authorization-server issuer URL.
- `FINRAG_MCP_OAUTH_RESOURCE`: exact MCP resource URI, for example
  `https://api.example.com/mcp`.
- `FINRAG_MCP_OAUTH_INTROSPECTION_URL`: issuer's RFC 7662 endpoint.
- `FINRAG_MCP_OAUTH_CLIENT_ID` and `FINRAG_MCP_OAUTH_CLIENT_SECRET`: confidential
  introspection credentials; the secret must be a deployment secret.
- `FINRAG_MCP_OAUTH_TIMEOUT_SECONDS`: bounded introspection timeout.

Issuer, resource, and introspection URLs must be absolute HTTPS URLs. Requests
do not follow redirects, and tokens are introspected on every MCP HTTP request
so issuer revocation takes effect on the next request. The introspection
response must be active, unexpired, have a UUID `sub` matching a FINRAG user,
include the configured resource in `aud`, and contain `client_id` and a
space-delimited `scope`. An optional `iss` claim, if returned, must match the
configured issuer.

The authorization server must issue the following least-privilege scopes:

- `finrag:documents:read`
- `finrag:research:write`
- `finrag:financial:read`
- `finrag:reports:read`
- `finrag:reports:write`

The server validates the required scope for each tool and then independently
checks the user's active status, workspace membership, and role in FINRAG.
`generate_research_report` requires a FINRAG owner, admin, or researcher role.
Workspace IDs in tool arguments are selectors only; they never grant access.

`FINRAG_MCP_ALLOW_SESSION_BEARER` defaults to `false`. Setting it to `true`
enables the existing revocable FINRAG session token flow for internal
development only; it is not OAuth and must not be used as the remote-client
production authorization flow. When OAuth is configured, OAuth introspection
takes precedence. If OAuth configuration is absent and session bearer mode is
disabled, HTTP MCP requests fail closed.

STDIO does not use OAuth. It is an explicitly local development path, and the
configured local user is still subject to the same per-workspace role checks.
Do not configure `FINRAG_MCP_LOCAL_USER_ID` for hosted HTTP deployments.

## Tools

### Documents and evidence

- `search_documents`: bounded BM25 search through the shared
  `RetrievalService`; accepts workspace, query, limit, and metadata filters.
- `get_document_metadata`: return an authorized document's typed metadata.
- `retrieve_document_evidence`: shared hybrid evidence retrieval, with
  optional reranking and page/table/source provenance.
- `list_workspace_documents`: bounded, paginated document metadata from the
  shared `DocumentService`.
- `verify_citations`: validate document/version/page/chunk and source hashes
  through the shared research registry.

### Research and financial analysis

- `research_question`: execute the bounded LangGraph research workflow and
  return its answer, status, tool history, and verified citations.
- `analyze_company_financials`: run the same research workflow for a named
  company, optional fiscal period, optional document IDs, and optional focus
  query. It does not claim unsupported facts when evidence is missing.
- `compare_financial_periods`: compare two workspace-scoped observations for
  one company using deterministic arithmetic; outputs difference, percent
  change, units, periods, and calculation audit inputs.
- `calculate_financial_ratios`: calculate only supported ratios/growth metrics
  through the deterministic core financial services.

### Reports

- `generate_research_report`: enqueue private PDF, DOCX, and/or XLSX exports
  from a completed answer and its verified citations. It does not start a new
  research run or fabricate missing report evidence.
- `get_report_status`: return workspace-scoped durable job status, retries,
  failure code, and available formats without exposing private storage keys.

Report content and artifacts use the existing report builder, worker, and
workspace-scoped storage. This MCP tool set does not stream export bytes or
issue download links; an authorized FINRAG report download surface is still
needed for clients that must retrieve those bytes directly.

Legacy names (`search_financial_documents`, `retrieve_evidence`,
`calculate_financial_metrics`, and `compare_companies`) remain available as
compatibility aliases over the same shared core services. The server does not
implement parallel retrieval, arithmetic, document-storage, or report logic.

## Safety and operations

- Strict Pydantic inputs, bounded list sizes, response-size checks, and
  structured output envelopes.
- Tool errors use explicit non-secret error codes; prompt/document text is
  untrusted, user queries are PII-redacted, and API/provider credentials never
  appear in tool results.
- Every call is traced and measured; workspace-scoped calls append audit
  events. The API's current in-process rate limiter applies to mounted MCP
  requests; a distributed rate limiter is still required for multi-replica
  production.
- Streamable HTTP responses, including SSE, bypass response-body buffering so
  transport streams remain live. MCP request cancellation propagates through
  the SDK task and research execution.
- Health checks do not prove the configured issuer, external clients, model,
  vector database, or document workflow is operational.

## References

- [MCP Authorization specification](https://modelcontextprotocol.io/specification/latest/basic/authorization)
- [OAuth 2.0 Protected Resource Metadata (RFC 9728)](https://www.rfc-editor.org/rfc/rfc9728)
- [OAuth 2.0 Token Introspection (RFC 7662)](https://www.rfc-editor.org/rfc/rfc7662)
