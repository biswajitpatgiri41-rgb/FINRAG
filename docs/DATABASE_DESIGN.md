# Database Design — Initial Logical Model

Initial PostgreSQL entities:

- `users`: authenticated identities.
- `workspaces`: tenant boundary and workspace settings.
- `workspace_memberships`: roles and access grants.
- `documents`: owner workspace, original filename, storage key, content hash, status and version.
- `document_pages`: extracted page-level text and extraction status.
- `document_chunks`: chunk IDs, page/section references, text hashes and metadata.
- `research_sessions`: workspace, owner, title, status and timestamps.
- `messages`: user/assistant messages and provider/model metadata.
- `tool_invocations`: tool name, validated arguments summary, status and timing (never secrets).
- `research_artifacts`: reports and structured outputs.
- `audit_events`: security-relevant actions.

Qdrant stores dense vectors keyed by stable chunk IDs and filtered by workspace/document ACL metadata. PostgreSQL remains authoritative for identity and authorization. Every vector result must be re-authorized against canonical metadata before content is returned.
