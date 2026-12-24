"""The daily lead lists. Rows are only added.

It also joins the two lines that the migrations had become, one ending at 0084 and one at 0101.

Revision ID: 0102
Revises: 0101, 0084
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0102"
down_revision = ("0101", "0084")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lead_days",
        sa.Column("seq", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("is_sample", sa.Boolean(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("previous_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.UniqueConstraint("is_sample", "day", name="uq_lead_days_sample_day"),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT ON lead_days TO harness_api, harness_worker")
        op.execute("GRANT INSERT ON lead_days TO harness_worker")
        op.execute(
            "CREATE TRIGGER lead_days_append_only BEFORE UPDATE OR DELETE OR TRUNCATE "
            "ON lead_days FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()"
        )
        return
    for change in ("UPDATE", "DELETE"):
        op.execute(
            f"CREATE TRIGGER lead_days_no_{change.lower()} BEFORE {change} ON lead_days "
            "BEGIN SELECT RAISE(ABORT, 'lead_days is append-only'); END"
        )


def downgrade() -> None:
    op.drop_table("lead_days")
