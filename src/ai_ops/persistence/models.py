from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint("length(trim(title)) > 0", name="ck_incidents_title"),
        CheckConstraint("length(trim(service)) > 0", name="ck_incidents_service"),
        CheckConstraint(
            "length(trim(description)) > 0", name="ck_incidents_description"
        ),
        CheckConstraint(
            "severity IN ('SEV1', 'SEV2', 'SEV3', 'SEV4')",
            name="ck_incidents_severity",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'INVESTIGATING', 'MITIGATED', 'RESOLVED')",
            name="ck_incidents_status",
        ),
        Index("ix_incidents_created_id", "created_at", "id"),
        Index("ix_incidents_service_created_id", "service", "created_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(200))
    service: Mapped[str] = mapped_column(String(100))
    severity: Mapped[str] = mapped_column(String(4))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default="OPEN")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.clock_timestamp(),
    )


class ToolExecution(Base):
    __tablename__ = "tool_executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('SUCCEEDED', 'FAILED')", name="ck_tool_executions_status"
        ),
        CheckConstraint(
            "(run_id IS NULL) = (step_id IS NULL)", name="ck_tool_executions_run_step"
        ),
        UniqueConstraint("step_id", name="uq_tool_executions_step_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    tool_name: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    arguments_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    result_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    run_id: Mapped[UUID | None] = mapped_column(ForeignKey("agent_runs.id"), index=True)
    step_id: Mapped[UUID | None] = mapped_column(ForeignKey("run_steps.id"))


class ActionExecution(Base):
    __tablename__ = "action_executions"
    __table_args__ = (
        UniqueConstraint("run_id", "step_number", name="uq_action_executions_step"),
        CheckConstraint("step_number > 0", name="ck_action_executions_step"),
        CheckConstraint("attempts > 0", name="ck_action_executions_attempts"),
        CheckConstraint(
            "status IN ('STARTED', 'RETRYABLE', 'SUCCEEDED', 'FAILED', 'IN_DOUBT')",
            name="ck_action_executions_status",
        ),
        CheckConstraint(
            "(status = 'STARTED') = (result_json IS NULL)",
            name="ck_action_executions_result",
        ),
        CheckConstraint(
            "retry_policy IN ('READ_ONLY_IDEMPOTENT', 'WRITE_IDEMPOTENT', "
            "'WRITE_NON_IDEMPOTENT', 'NO_RETRY')",
            name="ck_action_executions_retry",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id"))
    step_number: Mapped[int]
    tool_name: Mapped[str] = mapped_column(String(64))
    arguments_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    approval_hash: Mapped[str | None] = mapped_column(String(64))
    retry_policy: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    attempts: Mapped[int]
    result_json: Mapped[dict[str, object] | None] = mapped_column(
        JSONB(none_as_null=True)
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.clock_timestamp(),
    )


class SimulatorService(Base):
    __tablename__ = "simulator_services"

    service_name: Mapped[str] = mapped_column(String(100), primary_key=True)
    generation: Mapped[UUID]
    snapshot_json: Mapped[dict[str, object]] = mapped_column(JSONB)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint(
            "current_state IN ('NEW', 'TRIAGE', 'GATHER_CONTEXT', 'PLAN', "
            "'AWAITING_APPROVAL', 'ACTION_SELECTED', 'EXECUTING', 'VERIFY', "
            "'RESOLVED', 'ESCALATED', 'FAILED')",
            name="ck_agent_runs_state",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'SUCCEEDED', 'ESCALATED', 'FAILED')",
            name="ck_agent_runs_status",
        ),
        CheckConstraint(
            "sequence_number >= 0 AND sequence_number <= max_steps",
            name="ck_agent_runs_sequence",
        ),
        CheckConstraint(
            "max_steps >= 1 AND max_steps <= 100", name="ck_agent_runs_budget"
        ),
        CheckConstraint(
            "(current_state = 'RESOLVED' AND status = 'SUCCEEDED' "
            "AND finished_at IS NOT NULL) "
            "OR (current_state = 'ESCALATED' AND status = 'ESCALATED' "
            "AND finished_at IS NOT NULL) "
            "OR (current_state = 'FAILED' AND status = 'FAILED' "
            "AND finished_at IS NOT NULL) "
            "OR (current_state NOT IN ('RESOLVED', 'ESCALATED', 'FAILED') "
            "AND status = 'ACTIVE' AND finished_at IS NULL)",
            name="ck_agent_runs_state_status",
        ),
        Index("ix_agent_runs_incident_created", "incident_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    incident_id: Mapped[UUID] = mapped_column(ForeignKey("incidents.id"))
    incident_snapshot_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    current_state: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(16))
    sequence_number: Mapped[int] = mapped_column(default=0)
    max_steps: Mapped[int] = mapped_column(default=30)
    budget_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    routing_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    simulator_scenario: Mapped[str | None] = mapped_column(String(32))
    model_provider: Mapped[str] = mapped_column(String(16), server_default="mock")
    model_name: Mapped[str] = mapped_column(
        String(100), server_default="deterministic-v1"
    )
    reasoning_effort: Mapped[str] = mapped_column(String(16), server_default="none")
    pending_decision_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    summary: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.clock_timestamp(),
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunStep(Base):
    __tablename__ = "run_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence_number", name="uq_run_steps_run_sequence"),
        CheckConstraint("sequence_number >= 0", name="ck_run_steps_sequence"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id"))
    sequence_number: Mapped[int]
    state_before: Mapped[str | None] = mapped_column(String(24))
    state_after: Mapped[str] = mapped_column(String(24))
    step_type: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ModelCall(Base):
    __tablename__ = "model_calls"
    __table_args__ = (
        CheckConstraint(
            "status IN ('SUCCEEDED', 'FAILED')", name="ck_model_calls_status"
        ),
        CheckConstraint("latency_ms >= 0", name="ck_model_calls_latency"),
        CheckConstraint("attempt IN (1, 2)", name="ck_model_call_attempt"),
        UniqueConstraint("step_id", "attempt", name="uq_model_calls_step_attempt"),
        Index("ix_model_calls_run_created", "run_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id"))
    step_id: Mapped[UUID] = mapped_column(ForeignKey("run_steps.id"))
    attempt: Mapped[int] = mapped_column(server_default="1")
    route: Mapped[str | None] = mapped_column(String(12))
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float)
    provider: Mapped[str] = mapped_column(String(16))
    model_name: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16))
    request_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    response_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    decision_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    error_json: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cached_input_tokens: Mapped[int | None]
    reasoning_tokens: Mapped[int | None]
    latency_ms: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'DENIED', 'EXPIRED', "
            "'INVALIDATED', 'CONSUMED')",
            name="ck_approval_requests_status",
        ),
        CheckConstraint(
            "expires_at > requested_at", name="ck_approval_requests_expiry"
        ),
        CheckConstraint(
            "(status = 'CONSUMED') = (consumed_at IS NOT NULL)",
            name="ck_approval_requests_consumed",
        ),
        UniqueConstraint("request_step_id", name="uq_approval_requests_step"),
        Index(
            "uq_approval_requests_open_run",
            "run_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'APPROVED')"),
        ),
        Index("ix_approval_requests_status_requested", "status", "requested_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id"), index=True)
    request_step_id: Mapped[UUID] = mapped_column(ForeignKey("run_steps.id"))
    tool_name: Mapped[str] = mapped_column(String(64))
    arguments_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    action_hash: Mapped[str] = mapped_column(String(64))
    environment_version: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunJob(Base):
    __tablename__ = "run_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('READY', 'LEASED', 'PAUSED', 'DONE', 'DEAD')",
            name="ck_run_jobs_status",
        ),
        CheckConstraint("failures >= 0", name="ck_run_jobs_failures"),
        CheckConstraint(
            "(status = 'LEASED' AND lease_token IS NOT NULL "
            "AND leased_until IS NOT NULL) "
            "OR (status <> 'LEASED' AND lease_token IS NULL AND leased_until IS NULL)",
            name="ck_run_jobs_lease",
        ),
        Index("ix_run_jobs_poll", "status", "available_at"),
        Index("ix_run_jobs_expiry", "status", "leased_until"),
    )

    run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(12), server_default="READY")
    failures: Mapped[int] = mapped_column(server_default="0")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    lease_token: Mapped[UUID | None]
    leased_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(100))
    traceparent: Mapped[str | None] = mapped_column(String(55))
