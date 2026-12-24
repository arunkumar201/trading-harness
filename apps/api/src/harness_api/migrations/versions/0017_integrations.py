"""Which integrations are on, with their settings, and how each is in every process.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0017
Revises: 0016
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

_MOMENT = sa.DateTime(timezone=True)
_EVERYONE = "harness_core, harness_api, harness_worker"


def upgrade() -> None:
    op.create_table(
        "integrations",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("settings", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=False),
        sa.Column("updated_at", _MOMENT, nullable=False),
    )
    op.create_table(
        "integration_status",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("process", sa.String(16), primary_key=True),
        sa.Column("instance", sa.String(128), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("checked_at", _MOMENT, nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        # Every process reads the switches and only the API, after an admin's sign-in, turns them.
        # Each says how it is doing itself. ``market`` has no role of its own yet.
        op.execute(f"GRANT SELECT ON integrations, integration_status TO {_EVERYONE}")
        op.execute("GRANT INSERT, UPDATE ON integrations TO harness_api")
        op.execute(
            "GRANT INSERT, UPDATE, DELETE ON integration_status TO harness_api, harness_worker"
        )


def downgrade() -> None:
    op.drop_table("integration_status")
    op.drop_table("integrations")
