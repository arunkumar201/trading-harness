"""How each person arranged the workspace: sections, columns, more watchlists and saved screens.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0070
Revises: 0050
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from harness_api.migrations.isolation import isolate

revision = "0070"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspaces",
        sa.Column("owner", sa.String(32), primary_key=True),
        sa.Column("workspace", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default"),
    )
    if op.get_bind().dialect.name == "postgresql":
        # Private to each person, so like the layouts only the API sees them.
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON workspaces TO harness_api")
        isolate("workspaces")


def downgrade() -> None:
    op.drop_table("workspaces")
