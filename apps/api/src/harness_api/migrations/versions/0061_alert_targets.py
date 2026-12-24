"""Where each organisation's alerts go besides the inbox in the app.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0061
Revises: 0060
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import isolate

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "alert_targets",
        sa.Column("organisation_id", sa.String(32), primary_key=True, server_default="default"),
        sa.Column("channel", sa.String(16), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("shown", sa.String(320), nullable=False),
        sa.Column("sealed", sa.Text(), nullable=False),
        sa.Column("code_hash", sa.String(64)),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        # Only the API sends alerts. No other process may read these.
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON alert_targets TO harness_api")
        isolate("alert_targets")


def downgrade() -> None:
    op.drop_table("alert_targets")
