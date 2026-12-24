"""People's broker connections, and the keys their own AI assistants read with.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0070
Revises: 0050
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import isolate

revision = "0070"
down_revision = "0050"
branch_labels = None
depends_on = None


def _organisation(*, key: bool) -> sa.Column[str]:
    return sa.Column(
        "organisation_id",
        sa.String(32),
        primary_key=key,
        nullable=False,
        server_default="default",
    )


def upgrade() -> None:
    op.create_table(
        "broker_connections",
        _organisation(key=True),
        sa.Column("owner_id", sa.String(32), primary_key=True),
        sa.Column("broker", sa.String(32), primary_key=True),
        sa.Column("state_hash", sa.String(64)),
        sa.Column("state_until", sa.DateTime(timezone=True)),
        sa.Column("account_label", sa.String(64)),
        sa.Column("sealed", sa.Text()),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("connected_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "mcp_keys",
        sa.Column("id", sa.String(32), primary_key=True),
        _organisation(key=False),
        sa.Column("key_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("owner_id", sa.String(32), nullable=False),
        sa.Column("user_id", sa.String(32)),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
    )
    if op.get_bind().dialect.name == "postgresql":
        for table in ("broker_connections", "mcp_keys"):
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO harness_api")
        # A scheduled agent run reads the holdings of whoever asked for it. It changes nothing.
        op.execute("GRANT SELECT ON broker_connections TO harness_worker")
        isolate("broker_connections")
        # A key has to be found before anyone knows whose it is, as a session cookie is.
        isolate("mcp_keys", purpose="sign_in")


def downgrade() -> None:
    op.drop_table("mcp_keys")
    op.drop_table("broker_connections")
