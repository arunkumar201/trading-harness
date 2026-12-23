"""Saved screen layouts, each with the person it belongs to.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "layouts",
        sa.Column("owner", sa.String(32), primary_key=True),
        sa.Column("name_key", sa.String(200), primary_key=True),
        sa.Column("layout", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        # Private to each person, so like the logins only the API sees them.
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON layouts TO harness_api")


def downgrade() -> None:
    op.drop_table("layouts")
