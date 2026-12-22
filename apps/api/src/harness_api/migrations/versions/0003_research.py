"""Research runs.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Spelled out here, not imported from the models: a migration must not change when they do.
json_type = sa.JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
when = sa.DateTime(timezone=True)
active = sa.text("status IN ('queued', 'running')")


def upgrade() -> None:
    op.create_table(
        "research_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("question", sa.String(300), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("state", json_type, nullable=False),
        sa.Column("report", json_type),
        sa.Column("error", sa.Text()),
        sa.Column("owner", sa.String(200)),
        sa.Column("lease_until", when),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("created_at", when, nullable=False),
        sa.Column("updated_at", when, nullable=False),
    )
    op.create_index("ix_research_runs_created_at", "research_runs", ["created_at"])
    op.create_index(
        "uq_research_runs_active_request",
        "research_runs",
        ["symbol", "question"],
        unique=True,
        sqlite_where=active,
        postgresql_where=active,
    )


def downgrade() -> None:
    op.drop_table("research_runs")
