"""Who closed the first-steps guide, and the right to erase what a person leaves behind.

Only adds, so the version before this one keeps working next to it. The numbers up to 0039 are kept
for other branches.

Revision ID: 0040
Revises: 0022
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import isolate

revision = "0040"
down_revision = "0022"
branch_labels = None
depends_on = None

# An account that closes takes these with it. Until now the API could only add to them.
_PERSONAL = ("backtest_runs", "research_runs", "order_drafts", "jobs")


def upgrade() -> None:
    op.create_table(
        "guides",
        sa.Column("owner", sa.String(32), primary_key=True),
        sa.Column("hidden_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default"),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON guides TO harness_api")
        isolate("guides")
        for table in _PERSONAL:
            op.execute(f"GRANT DELETE ON {table} TO harness_api")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for table in _PERSONAL:
            op.execute(f"REVOKE DELETE ON {table} FROM harness_api")
    op.drop_table("guides")
