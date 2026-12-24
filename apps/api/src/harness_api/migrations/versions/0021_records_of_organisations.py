"""Whose each chat, message, backtest, research run, draft, layout, watchlist and job is.

Rows from before belong to the first organisation, and so do those that the version before this one
still writes. A job without an organisation is the platform's own, such as the daily prices.

Revision ID: 0021
Revises: 0020
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

TABLES = (
    "conversations",
    "messages",
    "backtest_runs",
    "research_runs",
    "order_drafts",
    "layouts",
    "watchlists",
)


def upgrade() -> None:
    for table in TABLES:
        op.add_column(
            table,
            sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default"),
        )
    op.add_column(
        "jobs", sa.Column("organisation_id", sa.String(32), nullable=True, server_default="default")
    )
    op.execute("UPDATE jobs SET organisation_id = NULL WHERE kind <> 'backtest'")


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM organisations")) != 1:
        raise RuntimeError("There is more than one organisation, so this can't be undone.")
    for table in ("jobs", *reversed(TABLES)):
        op.drop_column(table, "organisation_id")
