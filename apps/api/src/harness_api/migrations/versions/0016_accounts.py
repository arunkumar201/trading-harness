"""Temporary passwords, accounts that are turned off, two-step sign-in and where a session is from.

Only adds, so the version before this one keeps working next to it. That version doesn't know these
columns, so while both run it also lets in someone who is turned off or has two-step sign-in, with
their password alone. Stop it before you rely on either.

Revision ID: 0016
Revises: 0015
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

_MOMENT = sa.DateTime(timezone=True)
_USER_COLUMNS = (
    ("password_set_at", _MOMENT),
    ("disabled_at", _MOMENT),
    ("last_login_at", _MOMENT),
    ("totp_secret", sa.String(255)),
    ("totp_enabled_at", _MOMENT),
    ("totp_last_step", sa.BigInteger()),
)


def upgrade() -> None:
    for name, kind in _USER_COLUMNS:
        op.add_column("users", sa.Column(name, kind, nullable=True))
    op.add_column(
        "users",
        sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("login_sessions", sa.Column("client", sa.String(64), nullable=True))
    op.add_column("login_sessions", sa.Column("agent", sa.String(200), nullable=True))
    op.add_column("login_attempts", sa.Column("name_hash", sa.String(64), nullable=True))
    op.create_index("ix_login_attempts_name_hash", "login_attempts", ["name_hash"])
    op.create_table(
        "recovery_codes",
        sa.Column("user_id", sa.String(32), primary_key=True),
        sa.Column("code_hash", sa.String(64), primary_key=True),
    )
    op.create_table(
        "login_steps",
        sa.Column("id_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(32), nullable=False),
        sa.Column("expires_at", _MOMENT, nullable=False),
    )
    op.create_index("ix_login_steps_user_id", "login_steps", ["user_id"])
    if op.get_bind().dialect.name == "postgresql":
        # Like the other login tables: only the API sees them.
        for table in ("recovery_codes", "login_steps"):
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO harness_api")


def downgrade() -> None:
    # Someone who is turned off, or whose second step is missing, must not get in without it.
    op.execute(
        "DELETE FROM login_sessions WHERE user_id IN (SELECT id FROM users "
        "WHERE disabled_at IS NOT NULL OR must_change_password OR totp_enabled_at IS NOT NULL)"
    )
    op.drop_table("login_steps")
    op.drop_table("recovery_codes")
    op.drop_index("ix_login_attempts_name_hash", "login_attempts")
    op.drop_column("login_attempts", "name_hash")
    op.drop_column("login_sessions", "agent")
    op.drop_column("login_sessions", "client")
    op.drop_column("users", "must_change_password")
    for name, _ in reversed(_USER_COLUMNS):
        op.drop_column("users", name)
