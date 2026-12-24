"""Several weekdays for a goal, as the digits of the days: "024" is Monday, Wednesday and Friday.

Only adds, so the version before this one keeps working next to it. A row without it still goes by
``weekday``, so nothing has to be copied.

Revision ID: 0102
Revises: 0101
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0102"
down_revision = "0101"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("goals", sa.Column("weekdays", sa.String(7)))


def downgrade() -> None:
    op.drop_column("goals", "weekdays")
