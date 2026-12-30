"""Local STDIO entry point for FINRAG MCP."""

from __future__ import annotations

import asyncio
import os
from uuid import UUID

from finrag_core.authentication.service import AuthenticationService
from finrag_core.logging import configure_logging
from finrag_core.observability import configure_telemetry
from finrag_core.persistence.database import Database

from finrag_mcp.server import MCPRuntime, create_mcp_server


async def _run_stdio() -> None:
    database_url = os.environ.get("DATABASE_URL")
    token_pepper = os.environ.get("AUTH_TOKEN_PEPPER")
    local_user = os.environ.get("FINRAG_MCP_LOCAL_USER_ID")
    if not database_url or not token_pepper or not local_user:
        raise RuntimeError(
            "STDIO requires DATABASE_URL, AUTH_TOKEN_PEPPER, and "
            "FINRAG_MCP_LOCAL_USER_ID for an explicitly selected local identity"
        )
    database = Database(database_url)
    runtime = MCPRuntime(
        database=database,
        authentication=AuthenticationService(token_pepper),
        local_user_id=UUID(local_user),
    )
    try:
        await create_mcp_server(runtime).run_stdio_async()
    finally:
        await database.dispose()


def main() -> None:
    configure_logging()
    telemetry_runtime = configure_telemetry(
        service_name="finrag-mcp",
        endpoint=os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"),
    )
    try:
        asyncio.run(_run_stdio())
    finally:
        if telemetry_runtime is not None:
            telemetry_runtime.shutdown()


if __name__ == "__main__":
    main()
