"""Invitation links, which also give someone a new password.

Only the hash of a link's secret is kept. Looking one up by its secret comes before anybody knows
whose it is, so that one job may see the rows of every organisation.

Revision ID: 0025
Revises: 0024
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import isolate

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

_MOMENT = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "invitations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default"),
        sa.Column("secret_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("role", sa.String(16), nullable=True),
        sa.Column("user_id", sa.String(32), nullable=True),
        sa.Column("made_by", sa.String(64), nullable=False),
        sa.Column("created_at", _MOMENT, nullable=False),
        sa.Column("expires_at", _MOMENT, nullable=False),
        sa.Column("used_at", _MOMENT, nullable=True),
        sa.Column("withdrawn_at", _MOMENT, nullable=True),
        sa.CheckConstraint("(role IS NULL) <> (user_id IS NULL)", name="ck_invitations_for"),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON invitations TO harness_api")
        isolate("invitations", purpose="invitation")


def downgrade() -> None:
    op.drop_table("invitations")
