"""Limits that an operator sets for one customer, and the worker counts what the AI model cost.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0060
Revises: 0026
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import isolate

revision = "0060"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_limits",
        sa.Column("organisation_id", sa.String(32), primary_key=True, server_default="default"),
        sa.Column("meter", sa.String(32), primary_key=True),
        sa.Column("most", sa.BigInteger()),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON customer_limits TO harness_api")
        op.execute("GRANT SELECT ON customer_limits TO harness_worker")
        # Research calls the model in the worker, which has to look at the budget and count.
        op.execute("GRANT SELECT, INSERT ON subscriptions TO harness_worker")
        op.execute("GRANT SELECT, INSERT, UPDATE ON usage_counts TO harness_worker")
        isolate("customer_limits")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("REVOKE ALL ON subscriptions, usage_counts FROM harness_worker")
    op.drop_table("customer_limits")
