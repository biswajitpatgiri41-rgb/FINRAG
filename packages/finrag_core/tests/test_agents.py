import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from finrag_core.agents.conversations import ResearchConversationStore
from finrag_core.agents.graph import ResearchLimits, ResearchModelTimeoutError, ResearchOrchestrator
from finrag_core.agents.schemas import ResearchToolResult
from finrag_core.agents.tools import (
    TOOL_DESCRIPTIONS,
    ResearchExecutionContext,
    ResearchToolRegistry,
)
from finrag_core.persistence.database import Database
from finrag_core.persistence.models import (
    Base,
    User,
    Workspace,
)
from finrag_core.persistence.models import ChatMessage as StoredChatMessage
from finrag_core.persistence.models import ToolExecution as StoredToolExecution
from finrag_core.providers.base import (
    ChatChoice,
    ChatCompletion,
    ChatMessage,
    ChatProvider,
    ChatRequest,
    ChatStreamChoice,
    ChatStreamEvent,
    ProviderHealth,
    TokenUsage,
    ToolCall,
)
from finrag_core.providers.registry import ModelGateway, ProviderRegistry
from sqlalchemy import event, func, select
from sqlalchemy.engine.interfaces import DBAPIConnection


class ScriptedProvider(ChatProvider):
    provider_name = "test-provider"

    def __init__(
        self,
        *,
        tool_rounds: list[list[ToolCall]],
        understanding: dict[str, object] | None = None,
        delay_seconds: float = 0,
        plan_tools: list[str] | None = None,
    ) -> None:
        self.tool_rounds = list(tool_rounds)
        self.understanding = understanding or {
            "intent": "Research the requested financial information",
            "requested_facts": ["financial information"],
            "requires_documents": True,
            "requires_financial_calculation": False,
            "requires_company_comparison": False,
            "requires_citation_verification": True,
        }
        self.delay_seconds = delay_seconds
        self.plan_tools = plan_tools or ["search_documents", "retrieve_evidence"]
        self.supervisor_calls = 0
        self.seen_tools: list[str] = []
        self.offered_tools: list[list[str]] = []

    async def complete(self, request: ChatRequest) -> ChatCompletion:
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        system = request.messages[0].content or ""
        if request.response_format is not None:
            if system.startswith("Understand"):
                content = json.dumps(self.understanding)
            else:
                content = json.dumps(
                    {
                        "tasks": [
                            {"tool": tool, "purpose": "Research the requested information"}
                            for tool in self.plan_tools
                        ],
                        "rationale": "Use the available evidence tools.",
                    }
                )
            message = ChatMessage(role="assistant", content=content)
        else:
            self.supervisor_calls += 1
            self.offered_tools.append([tool.function.name for tool in request.tools or []])
            calls = (
                self.tool_rounds[self.supervisor_calls - 1]
                if self.supervisor_calls <= len(self.tool_rounds)
                else []
            )
            self.seen_tools.extend(call.name for call in calls)
            message = ChatMessage(role="assistant", tool_calls=calls or None)
        return ChatCompletion(
            request_id=str(uuid4()),
            provider=self.provider_name,
            model="test-model",
            choices=[ChatChoice(index=0, message=message)],
            usage=TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            latency_ms=0,
        )

    async def _stream(self, request: ChatRequest) -> AsyncIterator[ChatStreamEvent]:
        yield ChatStreamEvent(
            provider=self.provider_name,
            model="test-model",
            choices=[ChatStreamChoice(index=0, content="Evidence is insufficient.")],
            done=True,
        )

    def stream(self, request: ChatRequest) -> AsyncIterator[ChatStreamEvent]:
        return self._stream(request)

    async def health_check(self) -> ProviderHealth:
        raise NotImplementedError

    async def aclose(self) -> None:
        return None


@pytest_asyncio.fixture
async def agent_environment(tmp_path: Path) -> AsyncIterator[dict[str, Any]]:
    database = Database(f"sqlite+aiosqlite:///{(tmp_path / 'agents.db').as_posix()}")

    @event.listens_for(database.engine.sync_engine, "connect")
    def enable_foreign_keys(connection: DBAPIConnection, _: object) -> None:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    owner = User(email="agent-owner@example.test", display_name="Agent Owner")
    workspace = Workspace(owner=owner, name="Agent workspace", slug="agent-workspace")
    async with database.session_factory() as session:
        session.add_all([owner, workspace])
        await session.commit()

    yield {
        "database": database,
        "owner_id": owner.id,
        "workspace_id": workspace.id,
    }
    await database.dispose()


def _call(name: str, arguments: dict[str, object]) -> ToolCall:
    return ToolCall(
        id=str(uuid4()),
        name=name,
        arguments=arguments,
    )


def _handlers():
    async def handler(
        context: ResearchExecutionContext,
        arguments: Any,
    ) -> ResearchToolResult:
        return ResearchToolResult(
            status="insufficient_evidence",
            summary="No matching evidence was found.",
            insufficient_evidence=True,
        )

    return {name: handler for name in TOOL_DESCRIPTIONS}


def _orchestrator(
    provider: ScriptedProvider,
    *,
    limits: ResearchLimits | None = None,
    checkpointer: Any = None,
    handlers: dict[str, Any] | None = None,
) -> ResearchOrchestrator:
    gateway = ModelGateway(
        ProviderRegistry({"test-provider": provider}),
        default_provider="test-provider",
    )
    registry = ResearchToolRegistry(handlers or _handlers())
    return ResearchOrchestrator(
        gateway,
        registry,
        checkpointer=checkpointer,
        limits=limits,
    )


async def _run(
    orchestrator: ResearchOrchestrator,
    environment: dict[str, Any],
    *,
    query: str = "Find evidence about revenue",
):
    async with environment["database"].session_factory() as session:
        return await orchestrator.run(
            session,
            user_id=environment["owner_id"],
            workspace_id=environment["workspace_id"],
            query=query,
        )


@pytest.mark.asyncio
async def test_orchestrator_executes_sequential_typed_tools_and_reports_insufficiency(
    agent_environment: dict[str, Any],
) -> None:
    provider = ScriptedProvider(
        tool_rounds=[
            [_call("search_documents", {"query": "FY2025 revenue", "limit": 4})],
            [_call("retrieve_evidence", {"query": "FY2025 revenue", "top_k": 3})],
        ]
    )
    result = await _run(_orchestrator(provider), agent_environment)

    assert provider.seen_tools == ["search_documents", "retrieve_evidence"]
    assert [record.status for record in result.tool_history] == [
        "insufficient_evidence",
        "insufficient_evidence",
    ]
    assert result.status == "insufficient_evidence"
    assert result.answer == "Evidence is insufficient."
    assert provider.offered_tools == [
        ["search_documents", "retrieve_evidence"],
        ["search_documents", "retrieve_evidence"],
        ["search_documents", "retrieve_evidence"],
    ]


@pytest.mark.asyncio
async def test_invalid_arguments_are_rejected_and_persisted(
    agent_environment: dict[str, Any],
) -> None:
    provider = ScriptedProvider(
        tool_rounds=[[_call("search_documents", {"query": "revenue", "unexpected": True})]]
    )
    result = await _run(_orchestrator(provider), agent_environment)

    assert result.tool_history[0].status == "rejected"
    assert result.tool_history[0].error_code == "invalid_tool_arguments"
    async with agent_environment["database"].session_factory() as session:
        stored = await session.scalar(select(StoredToolExecution))
        assert stored is not None
        assert stored.status == "failed"


@pytest.mark.asyncio
async def test_supervisor_cannot_execute_tools_outside_its_plan(
    agent_environment: dict[str, Any],
) -> None:
    provider = ScriptedProvider(
        tool_rounds=[[_call("retrieve_evidence", {"query": "revenue"})]],
        plan_tools=["search_documents"],
    )
    result = await _run(_orchestrator(provider), agent_environment)

    assert provider.offered_tools == [["search_documents"], ["search_documents"]]
    assert result.tool_history[0].status == "rejected"
    assert result.tool_history[0].error_code == "tool_not_in_research_plan"


@pytest.mark.asyncio
async def test_tool_failure_is_bounded_and_does_not_expose_exception_text(
    agent_environment: dict[str, Any],
) -> None:
    handlers = _handlers()

    async def failing_handler(
        context: ResearchExecutionContext,
        arguments: Any,
    ) -> ResearchToolResult:
        raise RuntimeError("private diagnostic detail")

    handlers["search_documents"] = failing_handler
    provider = ScriptedProvider(
        tool_rounds=[[_call("search_documents", {"query": "revenue"})]],
        plan_tools=["search_documents"],
    )
    result = await _run(_orchestrator(provider, handlers=handlers), agent_environment)

    assert result.tool_history[0].status == "failed"
    assert result.tool_history[0].error_code == "tool_execution_error"
    assert "private diagnostic detail" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_tool_timeout_is_persisted_as_a_bounded_failure(
    agent_environment: dict[str, Any],
) -> None:
    handlers = _handlers()

    async def slow_handler(
        context: ResearchExecutionContext,
        arguments: Any,
    ) -> ResearchToolResult:
        await asyncio.sleep(0.1)
        return ResearchToolResult(status="succeeded", summary="Late response")

    handlers["search_documents"] = slow_handler
    provider = ScriptedProvider(
        tool_rounds=[[_call("search_documents", {"query": "revenue"})]],
        plan_tools=["search_documents"],
    )
    result = await _run(
        _orchestrator(
            provider,
            limits=ResearchLimits(tool_timeout_seconds=0.01),
            handlers=handlers,
        ),
        agent_environment,
    )

    assert result.tool_history[0].status == "failed"
    assert result.tool_history[0].error_code == "tool_timeout"


@pytest.mark.asyncio
async def test_execution_limit_stops_additional_tool_calls(
    agent_environment: dict[str, Any],
) -> None:
    provider = ScriptedProvider(
        tool_rounds=[
            [_call("search_documents", {"query": "revenue"})],
            [_call("retrieve_evidence", {"query": "revenue"})],
        ]
    )
    result = await _run(
        _orchestrator(provider, limits=ResearchLimits(max_iterations=1, max_tool_calls=1)),
        agent_environment,
    )

    assert provider.supervisor_calls == 1
    assert len(result.tool_history) == 1
    assert result.status == "insufficient_evidence"


@pytest.mark.asyncio
async def test_interrupted_execution_can_resume_and_conversation_is_persisted(
    agent_environment: dict[str, Any],
) -> None:
    from langgraph.checkpoint.memory import InMemorySaver

    provider = ScriptedProvider(tool_rounds=[[_call("search_documents", {"query": "revenue"})]])
    checkpointer = InMemorySaver()
    orchestrator = _orchestrator(provider, checkpointer=checkpointer)
    async with agent_environment["database"].session_factory() as session:
        interrupted = await orchestrator.run(
            session,
            user_id=agent_environment["owner_id"],
            workspace_id=agent_environment["workspace_id"],
            query="Find revenue evidence",
            interrupt_before_tools=True,
        )
        assert interrupted.status == "interrupted"

    async with agent_environment["database"].session_factory() as session:
        resumed = await orchestrator.resume(
            session,
            user_id=agent_environment["owner_id"],
            workspace_id=agent_environment["workspace_id"],
            conversation_id=interrupted.conversation_id,
        )
        history = await ResearchConversationStore().restore_history(
            session,
            user_id=agent_environment["owner_id"],
            workspace_id=agent_environment["workspace_id"],
            conversation_id=interrupted.conversation_id,
        )

    assert resumed.status == "insufficient_evidence"
    assert [message.role for message in history] == ["user", "assistant"]
    async with agent_environment["database"].session_factory() as session:
        message_count = await session.scalar(select(func.count()).select_from(StoredChatMessage))
        assert message_count >= 4


@pytest.mark.asyncio
async def test_multiple_turns_restore_prior_conversation_messages(
    agent_environment: dict[str, Any],
) -> None:
    provider = ScriptedProvider(tool_rounds=[])
    orchestrator = _orchestrator(provider)
    first = await _run(orchestrator, agent_environment)
    async with agent_environment["database"].session_factory() as session:
        second = await orchestrator.run(
            session,
            user_id=agent_environment["owner_id"],
            workspace_id=agent_environment["workspace_id"],
            conversation_id=first.conversation_id,
            query="Compare the next reporting period",
        )
        history = await orchestrator.restore_conversation(
            session,
            user_id=agent_environment["owner_id"],
            workspace_id=agent_environment["workspace_id"],
            conversation_id=first.conversation_id,
        )

    assert second.conversation_id == first.conversation_id
    assert [message.role for message in history] == ["user", "assistant", "user", "assistant"]


@pytest.mark.asyncio
async def test_model_timeout_is_reported(
    agent_environment: dict[str, Any],
) -> None:
    provider = ScriptedProvider(tool_rounds=[], delay_seconds=0.05)
    orchestrator = _orchestrator(
        provider,
        limits=ResearchLimits(model_timeout_seconds=0.01),
    )
    with pytest.raises(ResearchModelTimeoutError):
        await _run(orchestrator, agent_environment)


@pytest.mark.asyncio
async def test_workspace_mismatch_does_not_restore_conversation(
    agent_environment: dict[str, Any],
) -> None:
    result = await _run(_orchestrator(ScriptedProvider(tool_rounds=[])), agent_environment)
    unrelated_workspace = uuid4()
    async with agent_environment["database"].session_factory() as session:
        with pytest.raises(LookupError):
            await ResearchConversationStore().restore_history(
                session,
                user_id=agent_environment["owner_id"],
                workspace_id=unrelated_workspace,
                conversation_id=result.conversation_id,
            )
