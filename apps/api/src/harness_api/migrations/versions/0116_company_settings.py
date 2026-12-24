"""Where a company is and what it trades. Every company until now is in India, on the NSE.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0116
Revises: 0115
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0116"
down_revision = "0115"
branch_labels = None
depends_on = None

_INDIA = (
    ("country", 2, "IN"),
    ("home_market", 16, "NSE"),
    ("currency", 3, "INR"),
    ("time_zone", 64, "Asia/Kolkata"),
)


def upgrade() -> None:
    for name, length, value in _INDIA:
        op.add_column(
            "organisations",
            sa.Column(name, sa.String(length), nullable=False, server_default=value),
        )


def downgrade() -> None:
    for name, _, _ in reversed(_INDIA):
        op.drop_column("organisations", name)
