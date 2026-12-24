"""The brief of each evening: the top leads, researched and ranked, for each organisation.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0114
Revises: 0113
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import isolate

revision = "0114"
down_revision = "0113"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "idea_briefs",
        sa.Column("organisation_id", sa.String(32), primary_key=True, server_default="default"),
        sa.Column("is_sample", sa.Boolean(), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("made_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT ON idea_briefs TO harness_api, harness_worker")
        op.execute("GRANT INSERT ON idea_briefs TO harness_worker")
        isolate("idea_briefs")


def downgrade() -> None:
    op.drop_table("idea_briefs")
