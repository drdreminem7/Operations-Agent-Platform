from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PREVIOUS_STATES = (
    "'NEW', 'TRIAGE', 'GATHER_CONTEXT', 'PLAN', 'ACTION_SELECTED', "
    "'EXECUTING', 'VERIFY', 'RESOLVED', 'ESCALATED', 'FAILED'"
)


def upgrade() -> None:
    op.drop_constraint("ck_agent_runs_state", "agent_runs", type_="check")
    op.create_check_constraint(
        "ck_agent_runs_state",
        "agent_runs",
        f"current_state IN ({PREVIOUS_STATES}, 'AWAITING_APPROVAL')",
    )
    op.create_table(
        "approval_requests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_runs.id"), nullable=False),
        sa.Column(
            "request_step_id", sa.Uuid(), sa.ForeignKey("run_steps.id"), nullable=False
        ),
        sa.Column("tool_name", sa.String(64), nullable=False),
        sa.Column("arguments_json", postgresql.JSONB(), nullable=False),
        sa.Column("action_hash", sa.String(64), nullable=False),
        sa.Column("environment_version", sa.String(100), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'DENIED', 'EXPIRED', "
            "'INVALIDATED', 'CONSUMED')",
            name="ck_approval_requests_status",
        ),
        sa.CheckConstraint(
            "expires_at > requested_at", name="ck_approval_requests_expiry"
        ),
        sa.CheckConstraint(
            "(status = 'CONSUMED') = (consumed_at IS NOT NULL)",
            name="ck_approval_requests_consumed",
        ),
        sa.UniqueConstraint("request_step_id", name="uq_approval_requests_step"),
    )
    op.create_index("ix_approval_requests_run_id", "approval_requests", ["run_id"])
    op.create_index(
        "uq_approval_requests_open_run",
        "approval_requests",
        ["run_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('PENDING', 'APPROVED')"),
    )
    op.create_index(
        "ix_approval_requests_status_requested",
        "approval_requests",
        ["status", "requested_at"],
    )


def downgrade() -> None:
    op.create_check_constraint(
        "ck_agent_runs_previous_state",
        "agent_runs",
        f"current_state IN ({PREVIOUS_STATES})",
    )
    op.drop_constraint("ck_agent_runs_state", "agent_runs", type_="check")
    op.execute(
        "ALTER TABLE agent_runs RENAME CONSTRAINT ck_agent_runs_previous_state "
        "TO ck_agent_runs_state"
    )
    op.drop_table("approval_requests")
