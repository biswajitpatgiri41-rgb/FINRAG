from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from finrag_core.agents.schemas import ResearchToolResult, ToolExecutionRecord
from finrag_core.authentication.schemas import WorkspaceRole
from finrag_core.authentication.service import AuthenticationService
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import Base, Role, User, Workspace, WorkspaceMembership
from finrag_mcp.auth import OAuthIntrospectionTokenVerifier, OAuthResourceServerConfig
from finrag_mcp.server import FINRAGTokenVerifier, MCPRuntime, create_mcp_http_app
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr
from sqlalchemy import event, select
from sqlalchemy.engine.interfaces import DBAPIConnection

TOKEN_PEPPER = "mcp-test-authentication-token-pepper-is-long-enough"


class ToolRegistryStub:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    async def execute(
        self,
        context: Any,
        *,
        tool_call_id: str,
        tool_name: str,
        arguments: dict[str, object],
    ) -> ToolExecutionRecord:
        self.calls.append((tool_name, arguments))
        return ToolExecutionRecord(
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            status="succeeded",
            arguments=arguments,
            result=ResearchToolResult(
                status="succeeded",
                summary="Test evidence response",
                data={"workspace_id": str(context.workspace_id)},
            ),
        )


@pytest_asyncio.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    result = Database(f"sqlite+aiosqlite:///{(tmp_path / 'mcp.db').as_posix()}")

    @event.listens_for(result.engine.sync_engine, "connect")
    def enable_foreign_keys(connection: DBAPIConnection, _: object) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with result.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield result
    await result.dispose()


async def _seed_mcp_fixture(database: Database) -> tuple[AuthenticationService, str, UUID, UUID]:
    auth = AuthenticationService(TOKEN_PEPPER)
    async with database.session_factory() as session:
        await auth.register(
            session,
            email="mcp-owner@example.test",
            display_name="MCP Owner",
            password="mcp-owner-test-password-123",
        )
        await auth.register(
            session,
            email="mcp-other@example.test",
            display_name="MCP Other",
            password="mcp-other-test-password-123",
        )
    async with database.session_factory() as session:
        owner = await session.scalar(select(User).where(User.email == "mcp-owner@example.test"))
        other = await session.scalar(select(User).where(User.email == "mcp-other@example.test"))
        assert owner is not None
        assert other is not None
        roles = {
            role: Role(name=role.value, description=role.value, is_system=True)
            for role in WorkspaceRole
        }
        session.add_all(roles.values())
        await session.flush()
        workspace = Workspace(name="Allowed", slug="mcp-allowed", owner_user_id=owner.id)
        private_workspace = Workspace(name="Private", slug="mcp-private", owner_user_id=other.id)
        session.add_all([workspace, private_workspace])
        await session.flush()
        session.add(
            WorkspaceMembership(
                workspace_id=workspace.id,
                user_id=owner.id,
                role_id=roles[WorkspaceRole.OWNER].id,
            )
        )
        await session.commit()
        owner_workspace_id = workspace.id
        private_workspace_id = private_workspace.id
    async with database.session_factory() as session:
        _, credentials = await auth.login(
            session,
            email="mcp-owner@example.test",
            password="mcp-owner-test-password-123",
            remote_ip="127.0.0.1",
        )
        access_token = credentials.access_token
    return auth, access_token, owner_workspace_id, private_workspace_id


@pytest.mark.asyncio
async def test_mcp_client_initializes_authenticates_and_calls_shared_tools(
    database: Database,
) -> None:
    authentication, token, workspace_id, private_workspace_id = await _seed_mcp_fixture(database)
    registry = ToolRegistryStub()
    runtime = MCPRuntime(
        database=database,
        authentication=authentication,
        tool_registry=registry,
        allow_session_bearer=True,
    )
    assert await FINRAGTokenVerifier(runtime).verify_token(token) is not None
    app = create_mcp_http_app(runtime)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client,
    ):
        health = await client.get("/mcp/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "service": "finrag-mcp"}
        client.headers["Authorization"] = f"Bearer {token}"
        async with (
            streamable_http_client(
                "http://localhost:8000/mcp",
                http_client=client,
                terminate_on_close=False,
            ) as (read_stream, write_stream, _),
            ClientSession(read_stream, write_stream) as mcp_client,
        ):
            await mcp_client.initialize()
            discovered = await mcp_client.list_tools()
            names = {tool.name for tool in discovered.tools}
            assert {
                "search_documents",
                "get_document_metadata",
                "retrieve_document_evidence",
                "research_question",
                "compare_financial_periods",
                "calculate_financial_ratios",
                "analyze_company_financials",
                "generate_research_report",
                "get_report_status",
                "list_workspace_documents",
            } <= names
            assert {
                "search_financial_documents",
                "retrieve_evidence",
                "calculate_financial_metrics",
                "compare_companies",
                "verify_citations",
                "get_document_metadata",
            } <= names

            search = await mcp_client.call_tool(
                "search_financial_documents",
                arguments={
                    "request": {
                        "workspace_id": str(workspace_id),
                        "query": "revenue",
                    }
                },
            )
            assert search.isError is False
            assert search.structuredContent is not None
            assert search.structuredContent["tool_name"] == "search_financial_documents"
            assert token not in str(search.structuredContent)
            assert registry.calls[-1][0] == "search_documents"

            direct_search = await mcp_client.call_tool(
                "search_documents",
                arguments={
                    "request": {
                        "workspace_id": str(workspace_id),
                        "query": "cash flow",
                    }
                },
            )
            assert direct_search.isError is False
            assert registry.calls[-1][0] == "search_documents"

            calculation = await mcp_client.call_tool(
                "calculate_financial_metrics",
                arguments={
                    "request": {
                        "workspace_id": str(workspace_id),
                        "metric": "revenue",
                        "observation_ids": [str(uuid4())],
                    }
                },
            )
            assert calculation.isError is False
            assert calculation.structuredContent is not None
            assert calculation.structuredContent["tool_name"] == "calculate_financial_metrics"
            assert registry.calls[-1][0] == "calculate_financial_metrics"

            denied = await mcp_client.call_tool(
                "search_financial_documents",
                arguments={
                    "request": {
                        "workspace_id": str(private_workspace_id),
                        "query": "revenue",
                    }
                },
            )
            assert denied.isError is True
            assert registry.calls[-1][0] == "calculate_financial_metrics"


@pytest.mark.asyncio
async def test_mcp_http_requires_a_valid_finrag_session(database: Database) -> None:
    app = create_mcp_http_app(MCPRuntime(database=database))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://localhost:8000",
        ) as client,
    ):
        response = await client.post("/mcp", json={"jsonrpc": "2.0"})
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer ")


@pytest.mark.asyncio
async def test_mcp_oauth_metadata_scopes_and_revocation(database: Database) -> None:
    authentication, native_token, workspace_id, _ = await _seed_mcp_fixture(database)
    native_access = await FINRAGTokenVerifier(
        MCPRuntime(database=database, authentication=authentication)
    ).verify_token(native_token)
    assert native_access is not None
    active = True

    def introspect(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "active": active,
                "client_id": "test-external-client",
                "sub": native_access.subject,
                "aud": "https://api.example.test/mcp",
                "iss": "https://identity.example.test",
                "exp": 4_102_444_800,
                "scope": "finrag:documents:read",
            },
        )

    oauth_config = OAuthResourceServerConfig(
        issuer="https://identity.example.test",
        resource="https://api.example.test/mcp",
        introspection_endpoint="https://identity.example.test/oauth/introspect",
        client_id="finrag-mcp",
        client_secret=SecretStr("test-client-secret"),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(introspect)) as oauth_client:
        verifier = OAuthIntrospectionTokenVerifier(oauth_config, client=oauth_client)
        runtime = MCPRuntime(
            database=database,
            authentication=authentication,
            tool_registry=ToolRegistryStub(),
            oauth_config=oauth_config,
            oauth_token_verifier=verifier,
        )
        app = create_mcp_http_app(runtime)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="https://api.example.test",
            ) as client,
        ):
            metadata = await client.get("/.well-known/oauth-protected-resource/mcp")
            assert metadata.status_code == 200
            assert metadata.json()["authorization_servers"] == ["https://identity.example.test"]
            assert "finrag:reports:write" in metadata.json()["scopes_supported"]
            assert (await client.get("/.well-known/oauth-protected-resource")).status_code == 404

            challenge = await client.post("/mcp", json={"jsonrpc": "2.0"})
            assert challenge.status_code == 401
            assert (
                'resource_metadata="https://api.example.test/'
                ".well-known/oauth-protected-resource/mcp"
            ) in challenge.headers["www-authenticate"]

            client.headers["Authorization"] = "Bearer opaque-test-access-token"
            async with (
                streamable_http_client(
                    "http://localhost:8000/mcp",
                    http_client=client,
                    terminate_on_close=False,
                ) as (read_stream, write_stream, _),
                ClientSession(read_stream, write_stream) as mcp_client,
            ):
                await mcp_client.initialize()
                tools = {item.name for item in (await mcp_client.list_tools()).tools}
                assert "research_question" in tools
                assert "generate_research_report" in tools
                call = await mcp_client.call_tool(
                    "search_documents",
                    arguments={
                        "request": {
                            "workspace_id": str(workspace_id),
                            "query": "revenue",
                        }
                    },
                )
                assert call.isError is False
                denied = await mcp_client.call_tool(
                    "research_question",
                    arguments={
                        "request": {
                            "workspace_id": str(workspace_id),
                            "query": "revenue",
                        }
                    },
                )
                assert denied.isError is True
                assert "insufficient_scope" in str(denied)

            active = False
            revoked = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 99,
                    "method": "tools/list",
                },
            )
            assert revoked.status_code == 401
