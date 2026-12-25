"""Files that a person adds to a question of a chat.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0110
Revises: 0102
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import isolate, open_up, same_organisation

revision = "0110"
down_revision = "0102"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_attachments",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("owner_id", sa.String(32), nullable=False, index=True),
        # Null until a question takes it.
        sa.Column(
            "message_id",
            sa.String(32),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            index=True,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("media_type", sa.String(40), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("data", sa.LargeBinary, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default"),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON chat_attachments TO harness_api")
        isolate("chat_attachments")
        same_organisation("chat_attachments", "message_id", "messages", cascade=True)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        open_up("chat_attachments")
    op.drop_table("chat_attachments")
