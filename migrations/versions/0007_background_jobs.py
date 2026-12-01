from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "run_jobs",
        sa.Column(
            "run_id", sa.Uuid(), sa.ForeignKey("agent_runs.id"), primary_key=True
        ),
        sa.Column("status", sa.String(12), server_default="READY", nullable=False),
        sa.Column("failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
            nullable=False,
        ),
        sa.Column("lease_token", sa.Uuid()),
        sa.Column("leased_until", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(100)),
        sa.CheckConstraint(
            "status IN ('READY', 'LEASED', 'PAUSED', 'DONE', 'DEAD')",
            name="ck_run_jobs_status",
        ),
        sa.CheckConstraint("failures >= 0", name="ck_run_jobs_failures"),
        sa.CheckConstraint(
            "(status = 'LEASED' AND lease_token IS NOT NULL "
            "AND leased_until IS NOT NULL) "
            "OR (status <> 'LEASED' AND lease_token IS NULL AND leased_until IS NULL)",
            name="ck_run_jobs_lease",
        ),
    )
    op.create_index("ix_run_jobs_poll", "run_jobs", ["status", "available_at"])
    op.create_index("ix_run_jobs_expiry", "run_jobs", ["status", "leased_until"])


def downgrade() -> None:
    op.drop_table("run_jobs")
