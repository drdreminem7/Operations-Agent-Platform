from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("run_jobs", sa.Column("traceparent", sa.String(55)))


def downgrade() -> None:
    op.drop_column("run_jobs", "traceparent")
