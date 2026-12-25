"""The keys people give for their brokers, and the orders they confirm by hand there.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0120
Revises: 0115
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import isolate

revision = "0120"
down_revision = "0115"
branch_labels = None
depends_on = None


def upgrade() -> None:
    at = sa.DateTime(timezone=True)
    op.add_column("broker_connections", sa.Column("sealed_keys", sa.Text()))
    op.create_table(
        "broker_orders",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default"),
        sa.Column("owner_id", sa.String(32), nullable=False),
        sa.Column("broker", sa.String(32), nullable=False),
        sa.Column("demo", sa.Boolean(), nullable=False),
        sa.Column("client_order_id", sa.String(20), nullable=False, unique=True),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("exchange", sa.String(8), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("price", sa.Numeric(20, 4), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("filled_quantity", sa.Integer(), nullable=False),
        sa.Column("broker_order_id", sa.String(64)),
        sa.Column("message", sa.Text()),
        sa.Column("created_at", at, nullable=False),
        sa.Column("expires_at", at, nullable=False),
        sa.Column("sent_at", at),
    )
    op.create_index("ix_broker_orders_owner", "broker_orders", ["owner_id", "broker", "created_at"])
    op.create_index("ix_broker_orders_sent", "broker_orders", ["organisation_id", "sent_at"])
    if op.get_bind().dialect.name == "postgresql":
        # Not for harness_worker: nothing that runs by itself has anything to do with these.
        op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON broker_orders TO harness_api")
        isolate("broker_orders")


def downgrade() -> None:
    op.drop_table("broker_orders")
    op.drop_column("broker_connections", "sealed_keys")
