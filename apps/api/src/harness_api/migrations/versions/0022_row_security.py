"""PostgreSQL refuses the rows of another organisation, also when our own filter is forgotten.

From here on a transaction that doesn't say whose work it does sees no rows of these tables. So the
version before this one can't run next to it on PostgreSQL. SQLite has no row security, and the app
refuses a second organisation there.

Revision ID: 0022
Revises: 0021
"""

from __future__ import annotations

from alembic import op

from harness_api.migrations.isolation import (
    any_organisation,
    isolate,
    open_up,
    same_organisation,
)

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

# With the one job of the app that looks at all organisations, see ``harness_api.tenancy.OPENS``.
TABLES = {
    "users": "sign_in",
    "login_sessions": "sign_in",
    "conversations": None,
    "messages": None,
    "backtest_runs": None,
    "research_runs": "research",
    "order_drafts": None,
    "layouts": None,
    "watchlists": None,
    "subscriptions": None,
    "usage_counts": None,
}


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    same_organisation("messages", "conversation_id", "conversations", cascade=True)
    for table, purpose in TABLES.items():
        isolate(table, purpose=purpose)
    isolate("jobs", purpose="jobs", unowned="everyone's")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for table in ("jobs", *reversed(TABLES)):
        open_up(table)
    any_organisation("messages", "conversation_id", "conversations")
