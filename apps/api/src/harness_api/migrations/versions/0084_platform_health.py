"""Which base backups were finished, an index to list the newest jobs, and a faster account write.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0084
Revises: 0083
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0084"
down_revision = "0083"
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
        # infra/backup/take.sh writes as the owner of the database. The app only reads.
        op.execute("GRANT SELECT ON backup_runs TO harness_api")
        # The account is one document that is written at every order. This packs it faster than the
        # usual way, where the server can. What is stored already stays as it is until the next one.
        if op.get_bind().scalar(
            sa.text(
                "SELECT 'lz4' = ANY(enumvals) FROM pg_settings"
                " WHERE name = 'default_toast_compression'"
            )
        ):
            op.execute("ALTER TABLE paper_accounts ALTER COLUMN state SET COMPRESSION lz4")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE paper_accounts ALTER COLUMN state SET COMPRESSION default")
    op.drop_index("ix_jobs_updated_at", "jobs")
    op.drop_table("backup_runs")
