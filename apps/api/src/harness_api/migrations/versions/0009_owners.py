"""Whose each chat, backtest, order draft and research run is.

Rows from before belong to the owner, who signs in with the password from the settings. So do rows
that the version before this one still writes, through the column's default. Going back to that
version shows everybody's chats to everybody again.

Two people may now research the same question at once. A downgrade keeps one of such runs
and stops the others, because the older index allows only one.

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

ACTIVE = "status IN ('queued', 'running')"
TABLES = {
    "conversations": "owner_id",
    "backtest_runs": "owner_id",
    "order_drafts": "owner_id",
    "research_runs": "requested_by",
}


def upgrade() -> None:
    for table, column in TABLES.items():
        op.add_column(
            table, sa.Column(column, sa.String(32), nullable=False, server_default="owner")
        )
    op.create_index("ix_conversations_owner_updated", "conversations", ["owner_id", "updated_at"])
    op.drop_index("ix_conversations_updated_at", "conversations")
    op.create_index("ix_backtest_runs_owner_created", "backtest_runs", ["owner_id", "created_at"])
    op.drop_index("ix_backtest_runs_created_at", "backtest_runs")
    _one_active_run_per("requested_by", "symbol", "question")


def downgrade() -> None:
    op.execute(
        "UPDATE research_runs SET status = 'cancelled', lease_until = NULL "
        "WHERE status IN ('queued', 'running') AND EXISTS (SELECT 1 FROM research_runs AS other "
        "WHERE other.symbol = research_runs.symbol AND other.question = research_runs.question "
        "AND other.status IN ('queued', 'running') AND other.id < research_runs.id)"
    )
    _one_active_run_per("symbol", "question")
    op.create_index("ix_backtest_runs_created_at", "backtest_runs", ["created_at"])
    op.drop_index("ix_backtest_runs_owner_created", "backtest_runs")
    op.create_index("ix_conversations_updated_at", "conversations", ["updated_at"])
    op.drop_index("ix_conversations_owner_updated", "conversations")
    for table, column in TABLES.items():
        op.drop_column(table, column)


def _one_active_run_per(*columns: str) -> None:
    name = "uq_research_runs_active_request"
    op.drop_index(name, "research_runs")
    op.create_index(
        name,
        "research_runs",
        list(columns),
        unique=True,
        sqlite_where=sa.text(ACTIVE),
        postgresql_where=sa.text(ACTIVE),
    )
