from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "incident_id", sa.Uuid(), sa.ForeignKey("incidents.id"), nullable=False
        ),
        sa.Column("incident_snapshot_json", postgresql.JSONB(), nullable=False),
        sa.Column("current_state", sa.String(24), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("max_steps", sa.Integer(), nullable=False),
        sa.Column("pending_decision_json", postgresql.JSONB(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "current_state IN ('NEW', 'TRIAGE', 'GATHER_CONTEXT', 'PLAN', "
            "'ACTION_SELECTED', 'EXECUTING', 'VERIFY', 'RESOLVED', "
            "'ESCALATED', 'FAILED')",
            name="ck_agent_runs_state",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'SUCCEEDED', 'ESCALATED', 'FAILED')",
            name="ck_agent_runs_status",
        ),
        sa.CheckConstraint(
            "sequence_number >= 0 AND sequence_number <= max_steps",
            name="ck_agent_runs_sequence",
        ),
        sa.CheckConstraint(
            "max_steps >= 1 AND max_steps <= 100", name="ck_agent_runs_budget"
        ),
        sa.CheckConstraint(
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
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_runs_incident_created", "agent_runs", ["incident_id", "created_at"]
    )
    op.create_table(
        "run_steps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_runs.id"), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("state_before", sa.String(24), nullable=True),
        sa.Column("state_after", sa.String(24), nullable=False),
        sa.Column("step_type", sa.String(24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("sequence_number >= 0", name="ck_run_steps_sequence"),
        sa.UniqueConstraint(
            "run_id", "sequence_number", name="uq_run_steps_run_sequence"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.add_column("tool_executions", sa.Column("run_id", sa.Uuid(), nullable=True))
    op.add_column("tool_executions", sa.Column("step_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_tool_executions_run", "tool_executions", "agent_runs", ["run_id"], ["id"]
    )
    op.create_foreign_key(
        "fk_tool_executions_step", "tool_executions", "run_steps", ["step_id"], ["id"]
    )
    op.create_index("ix_tool_executions_run_id", "tool_executions", ["run_id"])
    op.create_unique_constraint(
        "uq_tool_executions_step_id", "tool_executions", ["step_id"]
    )
    op.create_check_constraint(
        "ck_tool_executions_run_step",
        "tool_executions",
        "(run_id IS NULL) = (step_id IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_tool_executions_run_step", "tool_executions", type_="check")
    op.drop_constraint("uq_tool_executions_step_id", "tool_executions", type_="unique")
    op.drop_index("ix_tool_executions_run_id", table_name="tool_executions")
    op.drop_constraint("fk_tool_executions_step", "tool_executions", type_="foreignkey")
    op.drop_constraint("fk_tool_executions_run", "tool_executions", type_="foreignkey")
    op.drop_column("tool_executions", "step_id")
    op.drop_column("tool_executions", "run_id")
    op.drop_table("run_steps")
    op.drop_table("agent_runs")
