from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AgentStatus = Literal[
    "completed",
    "clarification_required",
    "approval_required",
    "iteration_limit",
    "failed",
]


class AgentRequest(BaseModel):
    """Customer-facing agent request."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(
        min_length=1,
        max_length=4000,
    )

    conversation_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
    )

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("Customer message cannot be empty.")

        return value


class ToolTrace(BaseModel):
    """Customer-safe tool execution trace."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(
        min_length=1,
        max_length=100,
    )

    arguments: dict[str, Any] = Field(default_factory=dict)

    success: bool

    executed: bool

    latency_ms: float = Field(ge=0)

    error_code: str | None = None

    outcome_unknown: bool = False


class AgentMetrics(BaseModel):
    """Agent execution and token usage metrics."""

    model_config = ConfigDict(extra="forbid")

    iterations: int = Field(default=0, ge=0)

    llm_calls: int = Field(default=0, ge=0)

    tool_calls: int = Field(default=0, ge=0)

    successful_tool_calls: int = Field(
        default=0,
        ge=0,
    )

    failed_tool_calls: int = Field(
        default=0,
        ge=0,
    )

    input_tokens: int = Field(default=0, ge=0)

    output_tokens: int = Field(default=0, ge=0)

    thinking_tokens: int = Field(default=0, ge=0)

    total_tokens: int = Field(default=0, ge=0)

    latency_ms: float = Field(default=0, ge=0)


class AgentResponse(BaseModel):
    """Structured response returned by Genie."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str = Field(
        min_length=1,
        max_length=64,
    )

    status: AgentStatus

    message: str = Field(min_length=1)

    tool_traces: list[ToolTrace] = Field(default_factory=list)

    metrics: AgentMetrics = Field(default_factory=AgentMetrics)

    effective_allergens: list[str] = Field(default_factory=list)

    error_code: str | None = None

    # The checkout token is intentionally never returned to the browser.
    preview: dict[str, Any] | None = None
    order: dict[str, Any] | None = None
    cart: dict[str, Any] | None = None
    approval_stage: Literal["first", "second"] | None = None
