from enum import StrEnum
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from ai_ops.domain.model_routing import RouteName
from ai_ops.domain.policy import PolicyDecision
from ai_ops.domain.runs import AgentContext, AgentDecision, RunState
from ai_ops.tools.registry import ToolDefinition


class ModelErrorCode(StrEnum):
    NOT_CONFIGURED = "NOT_CONFIGURED"
    TIMEOUT = "TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    AUTHENTICATION = "AUTHENTICATION"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    CONNECTION_ERROR = "CONNECTION_ERROR"
    INVALID_RESPONSE = "INVALID_RESPONSE"
    REFUSAL = "REFUSAL"
    INCOMPLETE = "INCOMPLETE"
    INVALID_DECISION = "INVALID_DECISION"
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    PROHIBITED_TOOL = "PROHIBITED_TOOL"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ModelFailure(BaseModel):
    code: ModelErrorCode
    message: str


class ModelProviderError(Exception):
    def __init__(self, code: ModelErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class TokenUsage(BaseModel):
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cached_input_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)


class ModelRequest(BaseModel):
    context: AgentContext
    current_state: RunState
    remaining_steps: int
    model_name: str
    reasoning_effort: str
    max_output_tokens: int
    tools: list[ToolDefinition]
    output_schema: dict[str, object]


class ModelResponse(BaseModel):
    output_text: str | None = None
    usage: TokenUsage = Field(default_factory=TokenUsage)
    response_id: str | None = None
    actual_model: str | None = None
    first_token_latency_ms: float | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    generation_tokens_per_second: float | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    error: ModelFailure | None = None


class ModelCallResult(BaseModel):
    id: UUID
    provider: str
    model_name: str
    request_json: dict[str, object]
    response_json: dict[str, object]
    usage: TokenUsage
    latency_ms: float
    attempt: int = 1
    route: RouteName | None = None
    estimated_cost_usd: float | None = None
    decision: AgentDecision | None = None
    error: ModelFailure | None = None
    policy_decision: PolicyDecision | None = None


class ModelProvider(Protocol):
    async def generate_decision(self, request: ModelRequest) -> ModelResponse: ...
