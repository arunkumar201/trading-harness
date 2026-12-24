"""Whose each audit row is.

A row from before keeps no organisation, because no row of this table may change, and then belongs
to the first one. The hash of a new row covers its organisation, so nobody can move a row.

Revision ID: 0024
Revises: 0023
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import isolate, open_up

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("audit_log", sa.Column("organisation_id", sa.String(32), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        isolate("audit_log", purpose="audit", unowned="first")


def downgrade() -> None:
    """The rows written since then don't fit the older version's check of the chain any more."""
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM organisations")) != 1:
        raise RuntimeError("There is more than one organisation, so this can't be undone.")
    if op.get_bind().dialect.name == "postgresql":
        open_up("audit_log")
    op.drop_column("audit_log", "organisation_id")
