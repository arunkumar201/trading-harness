"""Each person's notifications, and an organisation's webhooks with the log of what was sent.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0170
Revises: 0114
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from harness_api.migrations.isolation import isolate, same_organisation

revision = "0170"
down_revision = "0114"
branch_labels = None
depends_on = None

_TABLES = ("notifications", "notification_marks", "webhook_endpoints", "webhook_deliveries")


def _organisation(*, key: bool = False) -> sa.Column[str]:
    return sa.Column(
        "organisation_id",
        sa.String(32),
        nullable=False,
        server_default="default",
        primary_key=key,
    )


def _number() -> sa.Column[int]:
    kind = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    return sa.Column("seq", kind, primary_key=True, autoincrement=True)


def _only(rows: str) -> dict[str, Any]:
    return {"postgresql_where": sa.text(rows), "sqlite_where": sa.text(rows)}


def upgrade() -> None:
    at = sa.DateTime(timezone=True)
    json = sa.JSON().with_variant(JSONB(), "postgresql")

    op.add_column("outbox", sa.Column("told_at", at))
    # What happened before this version is no news.
    op.execute("UPDATE outbox SET told_at = created_at")
    op.create_index("ix_outbox_untold", "outbox", ["seq"], **_only("told_at IS NULL"))

    op.create_table(
        "notifications",
        _number(),
        _organisation(),
        sa.Column("id", sa.String(32), nullable=False, unique=True),
        sa.Column("owner_id", sa.String(32), nullable=False),
        sa.Column("event_id", sa.String(64), nullable=False),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("instrument_id", sa.String(64)),
        sa.Column("ref_id", sa.String(64)),
        sa.Column("is_sample", sa.Boolean(), nullable=False),
        sa.Column("at", at, nullable=False),
        sa.Column("created_at", at, nullable=False),
        sa.Column("read_at", at),
        sa.UniqueConstraint(
            "organisation_id", "owner_id", "event_id", name="uq_notifications_owner_event"
        ),
    )
    mine = ["organisation_id", "owner_id"]
    op.create_index("ix_notifications_owner_seq", "notifications", [*mine, "seq"])
    op.create_index("ix_notifications_unread", "notifications", mine, **_only("read_at IS NULL"))
    op.create_table(
        "notification_marks",
        _organisation(key=True),
        sa.Column("inbox_seq", sa.BigInteger(), nullable=False),
    )
    op.create_table(
        "webhook_endpoints",
        sa.Column("id", sa.String(32), primary_key=True),
        _organisation(),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("sealed", sa.Text(), nullable=False),
        sa.Column("events", json, nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", at, nullable=False),
        sa.Column("changed_at", at, nullable=False),
        sa.Column("failing_since", at),
        sa.Column("stopped", sa.Text()),
    )
    op.create_table(
        "webhook_deliveries",
        _number(),
        _organisation(),
        sa.Column("id", sa.String(32), nullable=False, unique=True),
        sa.Column(
            "webhook_id",
            sa.String(32),
            sa.ForeignKey("webhook_endpoints.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_id", sa.String(64), nullable=False),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_at", at, nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("tries", json, nullable=False),
        sa.Column("created_at", at, nullable=False),
        sa.Column("finished_at", at),
        sa.UniqueConstraint("webhook_id", "event_id", name="uq_webhook_deliveries_event"),
    )
    op.create_index(
        "ix_webhook_deliveries_webhook_seq", "webhook_deliveries", ["webhook_id", "seq"]
    )
    op.create_index(
        "ix_webhook_deliveries_due",
        "webhook_deliveries",
        ["next_at"],
        **_only("status = 'waiting'"),
    )
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(_TABLES)} TO harness_api")
    for table in ("notifications", "webhook_deliveries"):
        op.execute(f"GRANT USAGE ON SEQUENCE {table}_seq_seq TO harness_api")
    same_organisation("webhook_deliveries", "webhook_id", "webhook_endpoints", cascade=True)
    # The app looks which messages are due before it knows whose they are.
    isolate("webhook_deliveries", purpose="webhooks")
    for table in _TABLES[:3]:
        isolate(table)


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_table(table)
    op.drop_index("ix_outbox_untold", "outbox")
    op.drop_column("outbox", "told_at")
