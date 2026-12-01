from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agent_runs",
        sa.Column(
            "model_provider", sa.String(16), server_default="mock", nullable=False
        ),
    )
    op.add_column(
        "agent_runs",
        sa.Column(
            "model_name",
            sa.String(100),
            server_default="deterministic-v1",
            nullable=False,
        ),
    )
    op.add_column(
        "agent_runs",
        sa.Column(
            "reasoning_effort", sa.String(16), server_default="none", nullable=False
        ),
    )
    op.create_table(
        "model_calls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("agent_runs.id"), nullable=False),
        sa.Column("step_id", sa.Uuid(), sa.ForeignKey("run_steps.id"), nullable=False),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("model_name", sa.String(100), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("request_json", postgresql.JSONB(), nullable=False),
        sa.Column("response_json", postgresql.JSONB(), nullable=False),
        sa.Column("decision_json", postgresql.JSONB(), nullable=True),
        sa.Column("error_json", postgresql.JSONB(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cached_input_tokens", sa.Integer(), nullable=True),
        sa.Column("reasoning_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Float(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('SUCCEEDED', 'FAILED')", name="ck_model_calls_status"
        ),
        sa.CheckConstraint("latency_ms >= 0", name="ck_model_calls_latency"),
        sa.UniqueConstraint("step_id", name="uq_model_calls_step"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_model_calls_run_created", "model_calls", ["run_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("model_calls")
    op.drop_column("agent_runs", "reasoning_effort")
    op.drop_column("agent_runs", "model_name")
    op.drop_column("agent_runs", "model_provider")
