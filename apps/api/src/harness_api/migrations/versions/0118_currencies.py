"""The currency of each fill, ledger entry and holding. Everything until now is in rupees.

Only adds, so the version before this one keeps working next to it. The past isn't rewritten, which
the database refuses anyway: the default says what the old rows are in.

Revision ID: 0118
Revises: 0117
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0118"
down_revision = "0117"
branch_labels = None
depends_on = None

_TABLES = ("fills", "ledger_entries", "positions")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table, sa.Column("currency", sa.String(3), nullable=False, server_default="INR")
        )


def downgrade() -> None:
    """Refused when anything isn't in rupees: without its currency it would be taken for rupees."""
    bind = op.get_bind()
    for table in _TABLES:
        rows = sa.table(table, sa.column("currency"))
        if bind.scalar(sa.select(sa.exists().where(rows.c.currency != "INR"))):
            raise RuntimeError(f"{table} has amounts that aren't in rupees, so they need 0118.")
    for table in reversed(_TABLES):
        op.drop_column(table, "currency")
