from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "simulator_services",
        sa.Column("service_name", sa.String(100), primary_key=True),
        sa.Column("generation", sa.Uuid(), nullable=False),
        sa.Column("snapshot_json", postgresql.JSONB(), nullable=False),
    )
    op.create_table(
        "action_executions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_runs.id"), nullable=False),
        sa.Column("step_number", sa.Integer(), nullable=False),
        sa.Column("tool_name", sa.String(64), nullable=False),
        sa.Column("arguments_json", postgresql.JSONB(), nullable=False),
        sa.Column("approval_hash", sa.String(64), nullable=True),
        sa.Column("retry_policy", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("result_json", postgresql.JSONB(none_as_null=True), nullable=True),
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
        sa.UniqueConstraint("run_id", "step_number", name="uq_action_executions_step"),
        sa.CheckConstraint("step_number > 0", name="ck_action_executions_step"),
        sa.CheckConstraint("attempts > 0", name="ck_action_executions_attempts"),
        sa.CheckConstraint(
            "status IN ('STARTED', 'RETRYABLE', 'SUCCEEDED', 'FAILED', 'IN_DOUBT')",
            name="ck_action_executions_status",
        ),
        sa.CheckConstraint(
            "(status = 'STARTED') = (result_json IS NULL)",
            name="ck_action_executions_result",
        ),
        sa.CheckConstraint(
            "retry_policy IN ('READ_ONLY_IDEMPOTENT', 'WRITE_IDEMPOTENT', "
            "'WRITE_NON_IDEMPOTENT', 'NO_RETRY')",
            name="ck_action_executions_retry",
        ),
    )


def downgrade() -> None:
    op.drop_table("action_executions")
    op.drop_table("simulator_services")
