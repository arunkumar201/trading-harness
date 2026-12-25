"""Macro series: every value we had for a day, and since when.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0081
Revises: 0080
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "macro_values",
        sa.Column("series_id", sa.String(40), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("known_at", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("value", sa.Numeric(20, 4), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        # The worker adds values and nobody changes one: a correction is a row of its own.
        op.execute("GRANT SELECT ON macro_values TO harness_core, harness_api, harness_worker")
        op.execute("GRANT INSERT ON macro_values TO harness_worker")


def downgrade() -> None:
    op.drop_table("macro_values")
