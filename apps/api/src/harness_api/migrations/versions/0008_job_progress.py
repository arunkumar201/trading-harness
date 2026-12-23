"""What a job has done so far, and whether someone asked it to stop.

Only adds columns, so the version before this one keeps working next to it. The rights in 0006 are
for the whole table, so they cover both.

Revision ID: 0008
Revises: 0006
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0006"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("jobs", sa.Column("progress", json_type, nullable=False, server_default="{}"))
    op.add_column(
        "jobs",
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("jobs", "cancel_requested")
    op.drop_column("jobs", "progress")
