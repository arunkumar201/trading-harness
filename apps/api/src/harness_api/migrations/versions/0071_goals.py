"""What people want looked at each day or week, and the reports of those runs.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0071
Revises: 0070
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from harness_api.migrations.isolation import isolate, same_organisation

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None

# The worker runs a goal as its owner, so it has to see whether that person may still sign in, and
# what they watch. It gets these columns and no password, secret or address.
_USERS = (
    "id, organisation_id, name, role, disabled_at, must_change_password, operator, totp_enabled_at"
)
_WATCHLISTS = "owner, organisation_id, symbols"


def _organisation() -> sa.Column[str]:
    return sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default")


def upgrade() -> None:
    at = sa.DateTime(timezone=True)
    op.create_table(
        "goals",
        sa.Column("id", sa.String(32), primary_key=True),
        _organisation(),
        sa.Column("owner_id", sa.String(32), nullable=False),
        sa.Column("user_id", sa.String(32)),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("at", sa.String(5), nullable=False),
        sa.Column("weekday", sa.Integer()),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("created_at", at, nullable=False),
        sa.Column("active_since", at, nullable=False),
        sa.Column("paused_at", at),
    )
    op.create_index("ix_goals_owner", "goals", ["owner_id"])
    op.create_table(
        "goal_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        _organisation(),
        sa.Column(
            "goal_id",
            sa.String(32),
            sa.ForeignKey("goals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scheduled", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("report", sa.Text(), nullable=False),
        sa.Column("tool_calls", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", at, nullable=False),
        sa.Column("started_at", at),
        sa.Column("finished_at", at),
    )
    op.create_index("ix_goal_runs_goal_created", "goal_runs", ["goal_id", "created_at"])
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON goals, goal_runs TO harness_api")
    op.execute("GRANT SELECT ON goals TO harness_worker")
    op.execute("GRANT SELECT, INSERT, UPDATE ON goal_runs TO harness_worker")
    op.execute(f"GRANT SELECT ({_USERS}) ON users TO harness_worker")
    op.execute(f"GRANT SELECT ({_WATCHLISTS}) ON watchlists TO harness_worker")
    same_organisation("goal_runs", "goal_id", "goals", cascade=True)
    # The worker looks for the goals that are due before it knows whose they are.
    isolate("goals", purpose="goals")
    isolate("goal_runs")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for columns, table in ((_USERS, "users"), (_WATCHLISTS, "watchlists")):
            op.execute(f"REVOKE SELECT ({columns}) ON {table} FROM harness_worker")  # noqa: S608 - ours
    op.drop_table("goal_runs")
    op.drop_table("goals")
