"""Named people with a role, and whose login a session is.

Only adds, so the version before this one keeps working next to it. That version has no roles, but
it can't open a session made here: the ids are hashed with another key (see ``auth``).

0007 is the audit log's ``target`` column, on a branch of its own. With that one merged first, set
``down_revision`` here to "0007".

Revision ID: 0008
Revises: 0006
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(32), nullable=False, unique=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('viewer', 'trader', 'admin')", name="ck_users_role"),
    )
    op.add_column("login_sessions", sa.Column("user_id", sa.String(32), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        # Like the other login tables: only the API sees them.
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON users TO harness_api")


def downgrade() -> None:
    # Without its user, a session would count as the owner's.
    op.execute("DELETE FROM login_sessions WHERE user_id IS NOT NULL")
    op.drop_column("login_sessions", "user_id")
    op.drop_table("users")
