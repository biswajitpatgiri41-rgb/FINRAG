"""Provider-independent typed chat contracts."""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

MessageRole = Literal["system", "user", "assistant", "tool"]
ToolChoice = Literal["none", "auto", "required"] | dict[str, object]


class FunctionDefinition(BaseModel):
    name: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    description: str | None = Field(default=None, max_length=1024)
    parameters: dict[str, object]
    strict: bool | None = None


class ChatTool(BaseModel):
    type: Literal["function"] = "function"
    function: FunctionDefinition


class ToolCall(BaseModel):
    id: str = Field(min_length=1, max_length=256)
    type: Literal["function"] = "function"
    name: str = Field(min_length=1, max_length=128)
    arguments: dict[str, object]


class ChatMessage(BaseModel):
    role: MessageRole
    content: str | None = None
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[ToolCall] | None = None


class ResponseFormat(BaseModel):
    type: Literal["json_object"] = "json_object"


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    model: str | None = Field(default=None, min_length=1, max_length=256)
    temperature: float | None = Field(default=None, ge=0, le=2)
    top_p: float | None = Field(default=None, gt=0, le=1)
    max_tokens: int | None = Field(default=None, gt=0, le=1_000_000)
    stop: str | list[str] | None = None
    tools: list[ChatTool] | None = None
    tool_choice: ToolChoice | None = None
    response_format: ResponseFormat | None = None
    user: str | None = Field(default=None, max_length=128)

    model_config = ConfigDict(extra="forbid")


class TokenUsage(BaseModel):
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)


class ChatChoice(BaseModel):
    index: int = Field(ge=0)
    message: ChatMessage
    finish_reason: str | None = None


class ChatCompletion(BaseModel):
    request_id: str
    provider: str
    model: str
    choices: list[ChatChoice] = Field(min_length=1)
    usage: TokenUsage | None = None
    latency_ms: float = Field(ge=0)


class ToolCallDelta(BaseModel):
    index: int = Field(ge=0)
    id: str | None = None
    name: str | None = None
    arguments_fragment: str | None = None


class ChatStreamChoice(BaseModel):
    index: int = Field(ge=0)
    role: MessageRole | None = None
    content: str | None = None
    tool_calls: list[ToolCallDelta] = Field(default_factory=list)
    finish_reason: str | None = None


class ChatStreamEvent(BaseModel):
    request_id: str | None = None
    provider: str
    model: str
    choices: list[ChatStreamChoice] = Field(default_factory=list)
    usage: TokenUsage | None = None
    done: bool = False
    latency_ms: float | None = Field(default=None, ge=0)


class ProviderHealth(BaseModel):
    provider: str
    configured: bool
    healthy: bool
    model: str | None = None
    latency_ms: float | None = Field(default=None, ge=0)
    error_code: str | None = None
    checked_at: datetime


class ChatProvider(Protocol):
    provider_name: str

    async def complete(self, request: ChatRequest) -> ChatCompletion:
        """Create a validated non-streaming completion."""

    def stream(self, request: ChatRequest) -> AsyncIterator[ChatStreamEvent]:
        """Yield normalized response deltas and a final completion event."""

    async def health_check(self) -> ProviderHealth:
        """Check provider and configured model availability without inference."""

    async def aclose(self) -> None:
        """Release provider-owned network resources."""


class StructuredCompletion[ModelT: BaseModel](BaseModel):
    completion: ChatCompletion
    parsed: ModelT
