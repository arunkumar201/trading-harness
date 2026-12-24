"""The customer's plan, and how much of it each month used.

Only adds, so the version before this one keeps working next to it. ``account_id`` is
``installation`` for the one customer of a server, and an organisation's id once there are some.

This month's counts start from what is there: questions in the chat, research runs and backtests.
Chats that were deleted before are not in them.

Revision ID: 0030
Revises: 0018
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0018"
branch_labels = None
depends_on = None

_COUNTED = {
    "assistant_messages": ("messages", "role = 'user'"),
    "research_runs": ("research_runs", "true"),
    "backtests": ("backtest_runs", "true"),
}


def upgrade() -> None:
    op.create_table(
        "subscriptions",
        sa.Column("account_id", sa.String(64), primary_key=True),
        sa.Column("plan", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trial_ends_at", sa.DateTime(timezone=True)),
    )
    usage = op.create_table(
        "usage_counts",
        sa.Column("account_id", sa.String(64), primary_key=True),
        sa.Column("meter", sa.String(32), primary_key=True),
        sa.Column("month", sa.Date(), primary_key=True),
        sa.Column("used", sa.BigInteger(), nullable=False),
    )
    bind = op.get_bind()
    first = datetime.now(ZoneInfo("Asia/Kolkata")).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    for meter, (table, condition) in _COUNTED.items():
        rows = sa.table(table, sa.column("created_at", sa.DateTime(timezone=True)))
        used = bind.scalar(
            sa.select(sa.func.count())
            .select_from(rows)
            .where(rows.c.created_at >= first.astimezone(UTC), sa.text(condition))
        )
        bind.execute(
            sa.insert(usage).values(
                account_id="installation", meter=meter, month=first.date(), used=used or 0
            )
        )
    if bind.dialect.name == "postgresql":
        # The worker starts nothing by itself that counts, so only the API writes here.
        for table in ("subscriptions", "usage_counts"):
            op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO harness_api")


def downgrade() -> None:
    op.drop_table("usage_counts")
    op.drop_table("subscriptions")
