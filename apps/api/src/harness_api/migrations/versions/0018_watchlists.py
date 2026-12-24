"""Watchlists, one for each person.

Only adds, so the version before this one keeps working next to it.

0017 is the switches of the integrations, on a branch of its own. With that one merged first, set
``down_revision`` to "0017" here.

Revision ID: 0018
Revises: 0016
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0018"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "watchlists",
        sa.Column("owner", sa.String(32), primary_key=True),
        sa.Column("symbols", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        # Private to each person, so like the layouts only the API sees them.
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON watchlists TO harness_api")


def downgrade() -> None:
    op.drop_table("watchlists")
