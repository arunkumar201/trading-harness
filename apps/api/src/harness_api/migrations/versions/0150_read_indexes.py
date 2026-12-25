"""Two indexes: a customer's own page of the audit log, and the sessions behind the equity curve.

The first is only for PostgreSQL. A SQLite file is one customer's, and its rows are read in order.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0150
Revises: 0114
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0150"
down_revision = "0114"
branch_labels = None
depends_on = None

_SESSIONS = sa.text("type = 'SessionStarted'")


def _postgres() -> bool:
    return op.get_context().dialect.name == "postgresql"


def upgrade() -> None:
    if _postgres():
        op.execute(
            "CREATE INDEX ix_audit_log_organisation_seq ON audit_log ((CASE WHEN organisation_id "
            "IS NULL THEN 'default' ELSE organisation_id END), seq)"
        )
    op.create_index(
        "ix_domain_events_sessions",
        "domain_events",
        ["account_id", "seq"],
        postgresql_where=_SESSIONS,
        sqlite_where=_SESSIONS,
    )


def downgrade() -> None:
    op.drop_index("ix_domain_events_sessions", "domain_events")
    if _postgres():
        op.execute("DROP INDEX ix_audit_log_organisation_seq")
