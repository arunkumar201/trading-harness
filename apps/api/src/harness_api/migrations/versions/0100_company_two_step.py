"""Each organisation's own rule on who must use two-step sign-in. Until one is chosen, nobody.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0100
Revises: 0095
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0100"
down_revision = "0095"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "organisations",
        sa.Column("two_step_required", sa.String(16), nullable=False, server_default="nobody"),
    )


def downgrade() -> None:
    op.drop_column("organisations", "two_step_required")
