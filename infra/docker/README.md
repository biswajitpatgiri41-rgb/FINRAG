# Container builds

The root `docker-compose.yml` is a **local infrastructure** profile only. It
starts PostgreSQL, Qdrant and Redis; it does not deploy the full FINRAG product.
All Compose images are pinned to explicit versions and verified OCI digests.
Published service ports bind to `127.0.0.1` and must not be used as-is in a
remote environment.

`python.Dockerfile` is a locked, non-editable, non-root Python image with API,
worker and MCP targets. Build from the repository root so workspace sources and
`uv.lock` are available:

```powershell
docker build -f infra/docker/python.Dockerfile --target api -t finrag-api:local .
docker build -f infra/docker/python.Dockerfile --target worker --build-arg FINRAG_PACKAGE=finrag-worker --build-arg FINRAG_EXTRA=indexing -t finrag-worker:local .
docker build -f infra/docker/python.Dockerfile --target mcp --build-arg FINRAG_PACKAGE=finrag-mcp -t finrag-mcp:local .
docker build -f apps/web/Dockerfile --build-arg NEXT_PUBLIC_FINRAG_API_URL=http://localhost:8000 -t finrag-web:local .
```

The web image uses Next.js standalone output and a non-root runtime user.
`NEXT_PUBLIC_FINRAG_API_URL` is embedded at build time and must be the intended
browser-reachable API URL. Do not pass server secrets as build arguments.

Docker was unavailable during Phase 15, so image builds, healthchecks, and
Compose schema/runtime behavior are NOT VERIFIED. Use an organization-approved
image update process to refresh digests. Production deployments additionally
need managed secrets, TLS, private networking, persistent storage, observability,
backups and recovery validation. No production deployment is claimed.
