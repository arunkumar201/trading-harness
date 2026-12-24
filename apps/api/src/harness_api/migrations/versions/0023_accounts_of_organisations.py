"""Whose each paper account is, and every order, fill, ledger entry and event under it.

What is there belongs to the first organisation. On PostgreSQL each row can only point at a row of
its own organisation, and row security covers these tables too. ``outbox`` may be read by the relay
for everybody.

Revision ID: 0023
Revises: 0022
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import (
    any_organisation,
    isolate,
    open_up,
    same_organisation,
)

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

# With what each row hangs on, parents first.
TABLES: dict[str, tuple[str, str] | None] = {
    "paper_accounts": None,
    "paper_orders": ("account_id", "paper_accounts"),
    "accounts": None,
    "orders": ("account_id", "accounts"),
    "order_events": ("order_id", "orders"),
    "fills": ("order_id", "orders"),
    "ledger_entries": ("account_id", "accounts"),
    "ledger_lines": ("entry_id", "ledger_entries"),
    "positions": ("account_id", "accounts"),
    "risk_limits": ("account_id", "accounts"),
    "domain_events": None,
    "outbox": None,
}


def upgrade() -> None:
    for table in TABLES:
        op.add_column(
            table,
            sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default"),
        )
    if op.get_bind().dialect.name != "postgresql":
        return
    for table, parent in TABLES.items():
        if parent is not None:
            same_organisation(table, *parent, cascade=table == "paper_orders")
        isolate(table, purpose="outbox" if table == "outbox" else None)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM organisations")) != 1:
        raise RuntimeError("There is more than one organisation, so this can't be undone.")
    for table, parent in reversed(TABLES.items()):
        if op.get_bind().dialect.name == "postgresql":
            open_up(table)
            if parent is not None:
                any_organisation(table, *parent)
        op.drop_column(table, "organisation_id")
