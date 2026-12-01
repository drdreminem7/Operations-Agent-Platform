from datetime import datetime
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai_ops.tools.base import ToolResult


class RunState(StrEnum):
    NEW = "NEW"
    TRIAGE = "TRIAGE"
    GATHER_CONTEXT = "GATHER_CONTEXT"
    PLAN = "PLAN"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    ACTION_SELECTED = "ACTION_SELECTED"
    EXECUTING = "EXECUTING"
    VERIFY = "VERIFY"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"
    FAILED = "FAILED"


class RunStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUCCEEDED = "SUCCEEDED"
    ESCALATED = "ESCALATED"
    FAILED = "FAILED"


class IncidentSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    service: str
    severity: str
    description: str
    started_at: datetime


class RootCause(StrEnum):
    HEALTHY = "healthy"
    BAD_DEPLOYMENT = "bad_deployment"
    CAPACITY = "capacity"
    DEPENDENCY_OUTAGE = "dependency_outage"
    CONFIGURATION = "configuration"
    DATABASE_SATURATION = "database_saturation"
    MEMORY_LEAK = "memory_leak"
    FEATURE_FLAG = "feature_flag"
    WORKER_BACKLOG = "worker_backlog"
    RATE_LIMIT = "rate_limit"
    UNKNOWN = "unknown"


class AgentDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    decision_type: Literal["CALL_TOOL", "ESCALATE"]
    root_cause: RootCause | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    reason: str = Field(min_length=1, max_length=2000)
    tool_name: str | None = None
    tool_arguments: dict[str, object] | None = None

    @model_validator(mode="after")
    def validate_action(self) -> Self:
        if self.decision_type == "CALL_TOOL":
            if not self.tool_name or self.tool_arguments is None:
                raise ValueError("Tool decisions require a name and arguments")
        elif self.tool_name is not None or self.tool_arguments is not None:
            raise ValueError("Escalation cannot contain a tool action")
        return self


class AgentContext(BaseModel):
    incident: IncidentSnapshot
    evidence: list[ToolResult]
