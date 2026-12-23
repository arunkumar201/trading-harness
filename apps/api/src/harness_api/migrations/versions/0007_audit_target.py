"""What each audit row is about: an account, a draft or a login session.

Only adds a column that may be empty, so the version before this one keeps working next to it.
Rows from before have no target, and their hashes still fit. The rights in 0006 are for the whole
table, so they cover it. A downgrade drops the targets, and ``verify`` then finds the rows that
had one.

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("audit_log", sa.Column("target", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("audit_log", "target")
