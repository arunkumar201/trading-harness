"""Watchlists, one for each person.

Only adds, so the version before this one keeps working next to it.

0017, the switches of the integrations, also follows 0016. This one was released before it, so both
stay as they are and 0019 follows the two: a database that has only one of them gets the other.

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
