"""The worker reads the facts a person let the assistant remember, for their scheduled goals.

Only adds a right, so the version before this one keeps working next to it.

Revision ID: 0110
Revises: 0084
"""

from __future__ import annotations

from alembic import op

revision = "0110"
down_revision = "0084"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT ON assistant_memory TO harness_worker")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("REVOKE SELECT ON assistant_memory FROM harness_worker")
