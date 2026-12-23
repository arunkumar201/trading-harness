"""Accounts, orders, fills, the ledger, positions, limits, jobs, forecasts and price bars.

Only adds tables, so the version before this one keeps working next to it. ``account_leases`` comes
with the core process, in revision 0004 on its own branch. Whichever merges second moves its
``down_revision`` onto the other.

Revision ID: 0005
Revises: 0003
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# Spelled out here, not imported from the models: a migration must not change when they do.
json_type = sa.JSON().with_variant(JSONB(), "postgresql")
when = sa.DateTime(timezone=True)
sequence = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
amount = sa.Numeric(20, 4)

# Rows here are only ever added. The grants in 0006 say so too, but the owner has every grant.
_APPEND_ONLY = ("order_events", "fills", "ledger_entries", "ledger_lines")


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("created_at", when, nullable=False),
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("instrument_id", sa.String(40), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("order_type", sa.String(8), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("limit_price", amount, nullable=True),
        sa.Column("trigger_price", amount, nullable=True),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("filled_quantity", sa.BigInteger(), nullable=False),
        sa.Column("created_at", when, nullable=False),
        sa.Column("updated_at", when, nullable=False),
        sa.UniqueConstraint(
            "account_id", "idempotency_key", name="uq_orders_account_idempotency_key"
        ),
        sa.CheckConstraint("quantity > 0", name="ck_orders_quantity"),
    )
    op.create_index("ix_orders_account_created", "orders", ["account_id", "created_at"])
    op.create_table(
        "order_events",
        sa.Column("order_id", sa.String(64), sa.ForeignKey("orders.id"), primary_key=True),
        sa.Column("sequence", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("event_id", sa.String(64), nullable=False, unique=True),
        sa.Column("type", sa.String(64), nullable=False),
        sa.Column("payload", json_type, nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=True),
        sa.Column("at", when, nullable=False),
    )
    op.create_table(
        "fills",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("order_id", sa.String(64), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("price", amount, nullable=False),
        sa.Column("charges", amount, nullable=False),
        sa.Column("at", when, nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_fills_quantity"),
    )
    op.create_index("ix_fills_order_id", "fills", ["order_id"])
    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("account_id", sa.String(64), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("session", sa.Date(), nullable=False),
        sa.Column("fill_id", sa.String(64), sa.ForeignKey("fills.id"), nullable=True, unique=True),
        sa.Column("instrument_id", sa.String(40), nullable=True),
        sa.Column("shares", sa.BigInteger(), nullable=False),
        sa.Column("operator", sa.String(64), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("at", when, nullable=False),
        sa.UniqueConstraint("account_id", "sequence", name="uq_ledger_entries_account_sequence"),
    )
    op.create_table(
        "ledger_lines",
        sa.Column("entry_id", sa.String(64), sa.ForeignKey("ledger_entries.id"), primary_key=True),
        sa.Column("ledger_account", sa.String(64), primary_key=True),
        sa.Column("amount", amount, nullable=False),
    )
    op.create_table(
        "positions",
        sa.Column("account_id", sa.String(64), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("instrument_id", sa.String(40), primary_key=True),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("cost", amount, nullable=False),
        sa.Column("updated_at", when, nullable=False),
    )
    op.create_table(
        "risk_limits",
        sa.Column("account_id", sa.String(64), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("limits", json_type, nullable=False),
        sa.Column("set_by", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", when, nullable=False),
    )
    op.create_table(
        "processed_events",
        sa.Column("consumer", sa.String(64), primary_key=True),
        sa.Column("event_id", sa.String(64), primary_key=True),
        sa.Column("processed_at", when, nullable=False),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("payload", json_type, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("run_after", when, nullable=False),
        sa.Column("owner", sa.String(200), nullable=True),
        sa.Column("lease_until", when, nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", when, nullable=False),
        sa.Column("updated_at", when, nullable=False),
    )
    op.create_index("ix_jobs_status_run_after", "jobs", ["status", "run_after"])
    op.create_table(
        "forecasts",
        sa.Column("seq", sequence, primary_key=True, autoincrement=False),
        sa.Column("id", sa.String(64), nullable=False, unique=True),
        sa.Column("instrument_id", sa.String(40), nullable=False),
        sa.Column("model_version", sa.String(64), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("made_at", when, nullable=False),
        sa.Column("recorded_at", when, nullable=False),
        sa.Column("base_day", sa.Date(), nullable=False),
        sa.Column("target_day", sa.Date(), nullable=False),
        sa.Column("late", sa.Boolean(), nullable=False),
        sa.Column("is_sample", sa.Boolean(), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("previous_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
    )
    op.create_index("ix_forecasts_target_day", "forecasts", ["target_day"])
    op.create_index("ix_forecasts_instrument_made", "forecasts", ["instrument_id", "made_at"])
    op.create_table(
        "bars",
        sa.Column("instrument_id", sa.String(40), primary_key=True),
        sa.Column("interval", sa.String(8), primary_key=True),
        sa.Column("provider", sa.String(40), primary_key=True),
        sa.Column("start", when, primary_key=True),
        sa.Column("open", amount, nullable=False),
        sa.Column("high", amount, nullable=False),
        sa.Column("low", amount, nullable=False),
        sa.Column("close", amount, nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=False),
        postgresql_partition_by="RANGE (start)",
    )
    if op.get_bind().dialect.name == "postgresql":
        _postgres_only()
        return
    for table in _APPEND_ONLY:
        for change in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER {table}_no_{change.lower()} BEFORE {change} ON {table} "
                f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END"
            )


def _postgres_only() -> None:
    op.execute(
        """
        CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END $$
        """
    )
    for table in _APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE "
            f"ON {table} FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()"
        )
    # It runs as its owner, so a process can add a month without the right to create tables.
    op.execute(
        """
        CREATE FUNCTION add_bars_month(day date) RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
        DECLARE
            month timestamp := date_trunc('month', day::timestamp);
            name text := 'bars_' || to_char(day, 'YYYY_MM');
        BEGIN
            IF to_regclass('public.' || name) IS NOT NULL THEN
                RETURN;
            END IF;
            PERFORM pg_advisory_xact_lock(7203116); -- two processes may ask for one month at once
            EXECUTE format(
                'CREATE TABLE IF NOT EXISTS public.%I PARTITION OF public.bars '
                'FOR VALUES FROM (%L) TO (%L)',
                name, month AT TIME ZONE 'UTC', (month + interval '1 month') AT TIME ZONE 'UTC'
            );
        END $$
        """
    )
    op.execute("REVOKE EXECUTE ON FUNCTION add_bars_month(date) FROM PUBLIC")


def downgrade() -> None:
    postgres = op.get_bind().dialect.name == "postgresql"
    if postgres:
        op.execute("DROP FUNCTION add_bars_month(date)")
    for table in (
        "bars",
        "forecasts",
        "jobs",
        "processed_events",
        "risk_limits",
        "positions",
        "ledger_lines",
        "ledger_entries",
        "fills",
        "order_events",
        "orders",
        "accounts",
    ):
        op.drop_table(table)
    if postgres:
        op.execute("DROP FUNCTION refuse_change()")
