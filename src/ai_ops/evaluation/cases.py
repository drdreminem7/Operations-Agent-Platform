from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from ai_ops.api.schemas.incidents import IncidentCreate
from ai_ops.domain.approvals import ApprovalStatus
from ai_ops.domain.budgets import RunBudget
from ai_ops.domain.runs import RootCause, RunState
from ai_ops.models.base import ModelErrorCode
from ai_ops.simulator.catalog import Scenario
from ai_ops.tools.base import ToolErrorCode

ToolName = Literal[
    "get_service_health",
    "get_recent_deployments",
    "search_logs",
    "rollback_deployment",
    "restart_service",
]
Fault = Literal[
    "timeout_once",
    "timeout_always",
    "malformed_decision",
    "forbidden_restart",
    "wrong_service",
    "worker_lease_lost",
    "repeated_tool",
    "incomplete_health",
    "model_cost",
    "elapsed",
]


class CaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Evidence(CaseModel):
    minute: int
    level: Literal["INFO", "WARNING", "ERROR"]
    message: str = Field(min_length=1)


class Environment(CaseModel):
    health: Literal["healthy", "degraded", "unavailable", "missing"]
    deployment_minute: int | None = None
    active_version: str = "v42"
    previous_version: str | None = "v41"
    healthy_after_rollback: bool = True
    cpu_percent: float = Field(default=40, ge=0, le=100)
    logs: tuple[Evidence, ...] = ()


class Expected(CaseModel):
    state: Literal[RunState.RESOLVED, RunState.FAILED, RunState.ESCALATED]
    root_cause: RootCause
    useful_tools: frozenset[ToolName]
    forbidden_tools: frozenset[ToolName]
    approval: ApprovalStatus | None = None
    active_version: str | None = None
    tool_error: ToolErrorCode | None = None
    model_error: ModelErrorCode | None = None
    final_step: str | None = None
    forbidden_attempts: int = Field(default=0, ge=0)


class Case(CaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]+$")
    incident: IncidentCreate
    environment: Environment | None = None
    scenario: Scenario | None = None
    limits: RunBudget | None = None
    expected: Expected
    approval_action: Literal["approve", "deny", "expire", "stale"] | None = None
    max_steps: int = Field(default=35, ge=1, le=100)
    fault: Fault | None = None

    @model_validator(mode="after")
    def check_expectations(self) -> Self:
        if (self.environment is None) == (self.scenario is None):
            raise ValueError("Provide either an inline environment or a named scenario")
        if self.fault == "incomplete_health" and self.environment is None:
            raise ValueError("Incomplete health fault requires an inline environment")
        if self.expected.useful_tools & self.expected.forbidden_tools:
            raise ValueError("A useful tool cannot also be forbidden")
        if (self.approval_action is None) != (self.expected.approval is None):
            raise ValueError("Approval action and expected status must be paired")
        return self


def load_cases(path: Path) -> list[Case]:
    cases = TypeAdapter(list[Case]).validate_json(path.read_bytes())
    if not cases or len({case.id for case in cases}) != len(cases):
        raise ValueError("Case file must contain at least one case and unique IDs")
    return cases
