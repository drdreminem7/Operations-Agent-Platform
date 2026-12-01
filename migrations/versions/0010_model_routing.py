from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("routing_json", postgresql.JSONB()))
    op.add_column(
        "model_calls",
        sa.Column("attempt", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column("model_calls", sa.Column("route", sa.String(12)))
    op.add_column("model_calls", sa.Column("estimated_cost_usd", sa.Float()))
    op.drop_constraint("uq_model_calls_step", "model_calls", type_="unique")
    op.create_unique_constraint(
        "uq_model_calls_step_attempt", "model_calls", ["step_id", "attempt"]
    )
    op.create_check_constraint(
        "ck_model_call_attempt", "model_calls", "attempt IN (1, 2)"
    )


def downgrade() -> None:
    op.create_unique_constraint("uq_model_calls_step", "model_calls", ["step_id"])
    op.drop_constraint("ck_model_call_attempt", "model_calls", type_="check")
    op.drop_constraint("uq_model_calls_step_attempt", "model_calls", type_="unique")
    op.drop_column("model_calls", "estimated_cost_usd")
    op.drop_column("model_calls", "route")
    op.drop_column("model_calls", "attempt")
    op.drop_column("agent_runs", "routing_json")
