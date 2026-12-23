"""The version of the saved account that the order tables match.

Only adds a column, so the version before this one keeps working next to it. Revisions 0007 and
0008 are on other branches (#49 and #41). Whichever merges second moves its ``down_revision``.

Revision ID: 0009
Revises: 0006
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts", sa.Column("version", sa.Integer(), nullable=False, server_default="0")
    )


def downgrade() -> None:
    op.drop_column("accounts", "version")
