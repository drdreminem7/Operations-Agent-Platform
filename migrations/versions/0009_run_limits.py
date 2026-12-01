from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("budget_json", postgresql.JSONB()))
    op.add_column("agent_runs", sa.Column("simulator_scenario", sa.String(32)))


def downgrade() -> None:
    op.drop_column("agent_runs", "simulator_scenario")
    op.drop_column("agent_runs", "budget_json")
