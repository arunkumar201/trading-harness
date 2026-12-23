"""News and world events, and the stocks each one bears on.

Only adds tables, so the version before this one keeps working next to it.

Revision ID: 0015
Revises: 0014
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

_READERS = "harness_core, harness_api, harness_worker"
_WRITERS = "harness_api, harness_worker"


def upgrade() -> None:
    moment = sa.DateTime(timezone=True)
    op.create_table(
        "world_events",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("category", sa.String(16), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("country", sa.String(2), nullable=True),
        sa.Column("source", sa.String(80), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("occurred_at", moment, nullable=True),
        sa.Column("available_at", moment, nullable=False),
        sa.Column("listed_at", moment, nullable=False),
        sa.Column("linked_at", moment, nullable=True),
    )
    op.create_index("ix_world_events_listed_at", "world_events", ["listed_at"])
    op.create_index("ix_world_events_linked_at", "world_events", ["linked_at"])
    op.create_table(
        "world_event_impacts",
        sa.Column(
            "event_id",
            sa.String(64),
            sa.ForeignKey("world_events.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("symbol", sa.String(40), primary_key=True),
        sa.Column("rule_id", sa.String(64), primary_key=True),
        sa.Column("sector", sa.String(80), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("strength", sa.String(8), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
    )
    op.create_index("ix_world_event_impacts_symbol", "world_event_impacts", ["symbol"])
    op.create_index("ix_world_event_impacts_sector", "world_event_impacts", ["sector"])
    if op.get_bind().dialect.name == "postgresql":
        for table in ("world_events", "world_event_impacts"):
            op.execute(f"GRANT SELECT ON {table} TO {_READERS}")
            op.execute(f"GRANT INSERT ON {table} TO {_WRITERS}")
        # An event is linked to stocks after it is stored. Nothing else of it may change.
        op.execute(f"GRANT UPDATE (linked_at) ON world_events TO {_WRITERS}")


def downgrade() -> None:
    op.drop_table("world_event_impacts")
    op.drop_table("world_events")
