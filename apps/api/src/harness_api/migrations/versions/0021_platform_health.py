"""Which base backups were finished, and an index to list the newest jobs.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0021
Revises: 0017
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "backup_runs",
        sa.Column("stamp", sa.String(32), primary_key=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_jobs_updated_at", "jobs", ["updated_at"])
    if op.get_bind().dialect.name == "postgresql":
        # scripts/backup.sh writes as the owner of the database. The app only reads.
        op.execute("GRANT SELECT ON backup_runs TO harness_api")


def downgrade() -> None:
    op.drop_index("ix_jobs_updated_at", "jobs")
    op.drop_table("backup_runs")
