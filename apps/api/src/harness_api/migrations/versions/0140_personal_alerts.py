"""Which alerts each person wants, and the e-mail that waits for them.

Only adds, so the version before this one keeps working next to it. The numbers 0096 to 0139 are
kept for other branches.

Revision ID: 0140
Revises: 0095
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from harness_api.migrations.isolation import isolate

revision = "0140"
down_revision = "0095"
branch_labels = None
depends_on = None

_TABLES = ("personal_alerts", "personal_alert_mail")


def _organisation() -> sa.Column[str]:
    return sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default")


def _time(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "personal_alerts",
        sa.Column("owner", sa.String(32), primary_key=True),
        sa.Column("choices", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("time_zone", sa.String(64), nullable=False),
        sa.Column("quiet_from", sa.String(5)),
        sa.Column("quiet_until", sa.String(5)),
        sa.Column("confirmed_email", sa.String(254)),
        sa.Column("code_hash", sa.String(64)),
        _time("code_until", nullable=True),
        sa.Column("inbox_seen", sa.BigInteger(), nullable=False),
        _time("stops_seen_at"),
        _time("updated_at"),
        _organisation(),
    )
    op.create_table(
        "personal_alert_mail",
        sa.Column("owner", sa.String(32), primary_key=True),
        sa.Column("source", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        _time("at"),
        sa.Column("held", sa.Boolean(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        _time("next_at"),
        _organisation(),
    )
    if op.get_bind().dialect.name == "postgresql":
        for table in _TABLES:
            # Private to each person, and only the API sends alerts.
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO harness_api")
            isolate(table)


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_table(table)
