"""A paper account for each trader, where a company wants that, and what holds for all of them.

A company has no row in ``company_paper`` until an admin asks for it, and its account stays as it
is. Only adds, so the version before this one keeps working next to it.

Revision ID: 0117
Revises: 0116
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.db import JsonColumn
from harness_api.migrations.isolation import isolate

revision = "0117"
down_revision = "0116"
branch_labels = None
depends_on = None

_TABLES = ("company_paper", "trader_accounts")
_EVERYONE = "harness_core, harness_api, harness_worker"


def upgrade() -> None:
    op.add_column("paper_accounts", sa.Column("day", sa.Date()))
    for name in ("at_stake", "day_loss"):
        op.add_column(
            "paper_accounts", sa.Column(name, sa.BigInteger(), nullable=False, server_default="0")
        )
    op.add_column(
        "paper_accounts",
        sa.Column("missed_stop", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "company_paper",
        sa.Column("organisation_id", sa.String(32), primary_key=True),
        sa.Column("own_accounts", sa.Boolean(), nullable=False),
        sa.Column("max_at_stake", sa.BigInteger(), nullable=False),
        sa.Column("max_day_loss", sa.BigInteger(), nullable=False),
        sa.Column("limits", JsonColumn, nullable=False),
        sa.Column("limits_by", sa.String(64), nullable=False),
        sa.Column("limits_reason", sa.Text(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("state_reason", sa.Text(), nullable=False),
        sa.Column("state_by", JsonColumn, nullable=False),
    )
    op.create_table(
        "trader_accounts",
        sa.Column("id", sa.String(12), primary_key=True),
        sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default"),
        sa.Column("owner_id", sa.String(32), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
    )
    if op.get_bind().dialect.name != "postgresql":
        return
    for table in _TABLES:
        op.execute(f"GRANT SELECT ON {table} TO {_EVERYONE}")
        op.execute(f"GRANT INSERT, UPDATE ON {table} TO harness_api")
        isolate(table, purpose="paper")
    # A stop, and a change of the limits, go through the process that writes the accounts.
    op.execute("GRANT UPDATE ON company_paper TO harness_core")


def downgrade() -> None:
    for table in _TABLES:
        op.drop_table(table)
    for name in ("missed_stop", "day_loss", "at_stake", "day"):
        op.drop_column("paper_accounts", name)
