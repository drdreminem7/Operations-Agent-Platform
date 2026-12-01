from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ai_ops.domain.executions import ActionStatus, RetryPolicy
from ai_ops.domain.model_routing import ProviderName, RoutingMode
from ai_ops.domain.runs import AgentDecision, IncidentSnapshot, RunState, RunStatus


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    background: bool = False
    max_steps: int = Field(default=30, ge=1, le=100, strict=True)
    model_provider: ProviderName | None = None
    model_routing: RoutingMode = "fixed"


class RunAdvance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_sequence_number: int = Field(ge=0, strict=True)


class RunResponse(BaseModel):
    id: UUID
    incident_id: UUID
    incident_snapshot: IncidentSnapshot
    current_state: RunState
    status: RunStatus
    sequence_number: int
    max_steps: int
    model_provider: str
    model_routing: RoutingMode
    model_name: str
    reasoning_effort: str
    pending_decision: AgentDecision | None
    summary: str | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class RunStepResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    sequence_number: int
    state_before: RunState | None
    state_after: RunState
    step_type: str
    reason: str
    payload_json: dict[str, object]
    created_at: datetime


class ActionExecutionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    step_number: int
    tool_name: str
    arguments_json: dict[str, object]
    approval_hash: str | None
    retry_policy: RetryPolicy
    status: ActionStatus
    attempts: int
    result_json: dict[str, object] | None
    created_at: datetime
    updated_at: datetime


class ModelCallResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    step_id: UUID
    provider: str
    attempt: int
    route: str | None
    estimated_cost_usd: float | None
    model_name: str
    status: str
    request_json: dict[str, object]
    response_json: dict[str, object]
    decision_json: dict[str, object] | None
    error_json: dict[str, object] | None
    input_tokens: int | None
    output_tokens: int | None
    cached_input_tokens: int | None
    reasoning_tokens: int | None
    latency_ms: float
    created_at: datetime


class RunJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: UUID
    status: Literal["READY", "LEASED", "PAUSED", "DONE", "DEAD"]
    failures: int
    available_at: datetime
    leased_until: datetime | None
    last_error: str | None
