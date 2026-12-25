"""What each person wants of the assistant.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0100
Revises: 0091
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from harness_api.migrations.isolation import isolate

revision = "0100"
down_revision = "0091"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_settings",
        sa.Column("owner", sa.String(32), primary_key=True),
        sa.Column("settings", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default"),
    )
    if op.get_bind().dialect.name == "postgresql":
        # Private to each person, as the queries keep it.
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON assistant_settings TO harness_api")
        # The worker reads it, so a goal leaves alone the tools its owner switched off.
        op.execute("GRANT SELECT ON assistant_settings TO harness_worker")
        isolate("assistant_settings")


def downgrade() -> None:
    op.drop_table("assistant_settings")
