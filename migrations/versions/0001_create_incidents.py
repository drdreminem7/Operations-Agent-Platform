from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "incidents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("service", sa.String(100), nullable=False),
        sa.Column("severity", sa.String(4), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), server_default="OPEN", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.CheckConstraint("length(trim(title)) > 0", name="ck_incidents_title"),
        sa.CheckConstraint("length(trim(service)) > 0", name="ck_incidents_service"),
        sa.CheckConstraint(
            "length(trim(description)) > 0", name="ck_incidents_description"
        ),
        sa.CheckConstraint(
            "severity IN ('SEV1', 'SEV2', 'SEV3', 'SEV4')", name="ck_incidents_severity"
        ),
        sa.CheckConstraint(
            "status IN ('OPEN', 'INVESTIGATING', 'MITIGATED', 'RESOLVED')",
            name="ck_incidents_status",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_incidents_created_id", "incidents", ["created_at", "id"])
    op.create_index(
        "ix_incidents_service_created_id", "incidents", ["service", "created_at", "id"]
    )


def downgrade() -> None:
    op.drop_table("incidents")
