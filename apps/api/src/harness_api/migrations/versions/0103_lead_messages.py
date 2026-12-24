"""Who wants the evening's leads by e-mail, and the last list each of them was sent.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0103
Revises: 0102
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import any_organisation, isolate, same_organisation

revision = "0103"
down_revision = "0102"
branch_labels = None
depends_on = None

_TABLE = "lead_message_choices"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column(
            "user_id",
            sa.String(32),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default"),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("when_empty", sa.Boolean(), nullable=False),
        sa.Column("last_day", sa.Date()),
        sa.Column("last_sent", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {_TABLE} TO harness_api")
    same_organisation(_TABLE, "user_id", "users", cascade=True)
    # The app looks who is due before it knows whose people they are.
    isolate(_TABLE, purpose="lead_messages")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        any_organisation(_TABLE, "user_id", "users")
    op.drop_table(_TABLE)
