"""Alerts, their messages and who sends them, in the main database instead of a file on one disk.

``packages/monitoring`` has its own SQL. It works in the schema ``alerts``, on views with the names
it knows. Each shows only the rows of the organisation that the transaction names, also to a login
that skips row security. Row security is the second lock, as on every customer's table.

The app copies the files into the tables when it first opens an organisation's alerts, see
``harness_api.alert_storage``. A migration can't: it runs where the files are not.

Only adds, so the version before this one keeps working next to it. It was numbered before the ones
that it follows were.

Revision ID: 0095
Revises: 0114
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import isolate

revision = "0095"
down_revision = "0114"
branch_labels = None
depends_on = None

# Each table, the name that the package knows it by, and what the view shows. ``rowid`` is what
# SQLite calls the order of arrival. The order of columns is the package's own. ``instrument_id`` is
# found as text: reading ``spec`` as JSON fails on a name with a zero character in it, and one such
# rule would then stop every query. Inside a text a quote is escaped, so only the key matches.
_VIEWS = {
    "alert_rules": (
        "alert_rules",
        "rule_id, revision, status, spec, created_us, updated_us, seq AS rowid, "
        """substring(spec FROM '"instrument_id": ?"([^"]*)"') AS instrument_id""",
    ),
    "alert_states": (
        "alert_state",
        "rule_id, is_sample, revision, armed, episode, last_fired_us, changed_us",
    ),
    "alert_firings": (
        "alert_firings",
        "firing_id, dedupe_key, rule_id, instrument_id, fired_us, market_us, is_sample, title, "
        "body, detail, seq AS rowid",
    ),
    "alert_bars": ("bars", "instrument_id, interval, is_sample, start_us, close, volume"),
    "alert_seen_events": ("seen_events", "source, event_id, seen_us"),
    "alert_messages": (
        "notifications",
        "notification_id, dedupe_key, kind, title, body, severity, instrument_id, ref_id, "
        "is_sample, created_us",
    ),
    "alert_deliveries": (
        "deliveries",
        "notification_id, channel, status, attempts, next_attempt_us, lease_until_us, "
        "last_error, updated_us, seq AS rowid",
    ),
    "alert_inbox": ("inbox", "seq, notification_id, delivered_us, read_us"),
    "alert_forecasts": (
        "forecasts",
        "seq, forecast_id, instrument_id, model_version, decision, made_us, recorded_us, "
        "base_day, target_day, late, is_sample, payload, prev_hash, hash",
    ),
    "alert_outcomes": (
        "forecast_outcomes",
        "seq, forecast_id, revision, status, evaluated_us, payload",
    ),
    "alert_thesis_events": (
        "thesis_events",
        "seq, dedupe_key, forecast_id, status, at_us, recorded_us, reason, detail",
    ),
    "alert_model_states": (
        "model_states",
        "seq, model_version, horizon_sessions, is_sample, state, at_us, actor, reason, measures",
    ),
    "alert_audit": (
        "audit_log",
        "seq, at_us, actor, action, object_id, detail, prev_hash, hash",
    ),
    "alert_numbers": ("numbers", "kind, last"),
    "alert_leases": ("leases", "holder, token, expires_at"),
    "alert_moves": ("moves", "moved_at"),
}
_NUMBERED = (
    "alert_inbox",
    "alert_forecasts",
    "alert_outcomes",
    "alert_thesis_events",
    "alert_model_states",
    "alert_audit",
)
_APPEND_ONLY = _NUMBERED[1:]
_OURS = "current_setting('app.organisation_id', true)"


def _text(name: str, length: int | None = None, **options: Any) -> sa.Column[str]:
    options.setdefault("nullable", False)
    return sa.Column(name, sa.String(length) if length else sa.Text(), **options)


def _number(name: str, kind: Any = sa.BigInteger, **options: Any) -> sa.Column[int]:
    options.setdefault("nullable", False)
    return sa.Column(name, kind(), autoincrement=False, **options)


def _flag(name: str, **options: Any) -> sa.Column[int]:
    return _number(name, sa.Integer, **options)


def _arrival() -> sa.Column[int]:
    return sa.Column("seq", sa.BigInteger(), sa.Identity(), nullable=False)


def _of_the_same(column: str, parent: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organisation_id", column], [f"{parent}.organisation_id", f"{parent}.{column}"]
    )


def _table(name: str, *columns: Any) -> None:
    postgres = op.get_bind().dialect.name == "postgresql"
    # The package's SQL knows no organisation, so the transaction's fills itself in.
    whose = sa.text(_OURS) if postgres else "default"
    op.create_table(
        name,
        sa.Column("organisation_id", sa.String(32), primary_key=True, server_default=whose),
        *columns,
    )


def upgrade() -> None:
    _alerts()
    _forecasts()
    _table(
        "alert_numbers",
        _text("kind", 32, primary_key=True),
        _number("last"),
    )
    _table(
        "alert_leases",
        _text("holder", 200),
        _number("token"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    _table("alert_moves", sa.Column("moved_at", sa.DateTime(timezone=True), nullable=False))
    if op.get_bind().dialect.name == "postgresql":
        _postgres_only()


def _alerts() -> None:
    _table(
        "alert_rules",
        _text("rule_id", 64, primary_key=True),
        _flag("revision"),
        _text("status", 16),
        _text("spec"),
        _number("created_us"),
        _number("updated_us"),
        _arrival(),
    )
    op.create_index("ix_alert_rules_status", "alert_rules", ["organisation_id", "status"])
    _table(
        "alert_states",
        _text("rule_id", 64, primary_key=True),
        _flag("is_sample", primary_key=True),
        _flag("revision"),
        _flag("armed"),
        _flag("episode"),
        _number("last_fired_us", nullable=True),
        _number("changed_us", nullable=True),
        _of_the_same("rule_id", "alert_rules"),
    )
    _table(
        "alert_firings",
        _text("firing_id", 64, primary_key=True),
        _text("dedupe_key"),
        _text("rule_id", 64),
        _text("instrument_id", nullable=True),
        _number("fired_us"),
        _number("market_us"),
        _flag("is_sample"),
        _text("title"),
        _text("body"),
        _text("detail"),
        _arrival(),
        _of_the_same("rule_id", "alert_rules"),
        sa.UniqueConstraint("organisation_id", "dedupe_key", name="uq_alert_firings_dedupe_key"),
    )
    op.create_index("ix_alert_firings_rule", "alert_firings", ["organisation_id", "rule_id", "seq"])
    _table(
        "alert_bars",
        _text("instrument_id", 64, primary_key=True),
        _text("interval", 8, primary_key=True),
        _flag("is_sample", primary_key=True),
        _number("start_us", primary_key=True),
        _text("close", 40),
        _number("volume", nullable=True),
    )
    _table(
        "alert_seen_events",
        _text("source", 32, primary_key=True),
        _text("event_id", 64, primary_key=True),
        _number("seen_us"),
    )
    _table(
        "alert_messages",
        _text("notification_id", 64, primary_key=True),
        _text("dedupe_key"),
        _text("kind", 32),
        _text("title"),
        _text("body"),
        _text("severity", 16),
        _text("instrument_id", nullable=True),
        _text("ref_id", nullable=True),
        _flag("is_sample"),
        _number("created_us"),
        sa.UniqueConstraint("organisation_id", "dedupe_key", name="uq_alert_messages_dedupe_key"),
    )
    _table(
        "alert_deliveries",
        _text("notification_id", 64, primary_key=True),
        _text("channel", 32, primary_key=True),
        _text("status", 16),
        _flag("attempts", server_default="0"),
        _number("next_attempt_us"),
        _number("lease_until_us", nullable=True),
        _text("last_error", nullable=True),
        _number("updated_us"),
        _arrival(),
        _of_the_same("notification_id", "alert_messages"),
    )
    op.create_index(
        "ix_alert_deliveries_due",
        "alert_deliveries",
        ["organisation_id", "status", "next_attempt_us"],
    )
    _table(
        "alert_inbox",
        _number("seq", primary_key=True),
        _text("notification_id", 64),
        _number("delivered_us"),
        _number("read_us", nullable=True),
        _of_the_same("notification_id", "alert_messages"),
        sa.UniqueConstraint("organisation_id", "notification_id", name="uq_alert_inbox_message"),
    )


def _forecasts() -> None:
    _table(
        "alert_forecasts",
        _number("seq", primary_key=True),
        _text("forecast_id"),
        _text("instrument_id"),
        _text("model_version"),
        _text("decision", 16),
        _number("made_us"),
        _number("recorded_us"),
        _text("base_day", 10),
        _text("target_day", 10),
        _flag("late"),
        _flag("is_sample"),
        _text("payload"),
        _text("prev_hash", 64),
        _text("hash", 64),
        sa.UniqueConstraint("organisation_id", "forecast_id", name="uq_alert_forecasts_forecast"),
    )
    op.create_index(
        "ix_alert_forecasts_target", "alert_forecasts", ["organisation_id", "target_day"]
    )
    _table(
        "alert_outcomes",
        _number("seq", primary_key=True),
        _text("forecast_id"),
        _flag("revision"),
        _text("status", 16),
        _number("evaluated_us"),
        _text("payload"),
        _of_the_same("forecast_id", "alert_forecasts"),
        sa.UniqueConstraint(
            "organisation_id", "forecast_id", "revision", name="uq_alert_outcomes_revision"
        ),
    )
    _table(
        "alert_thesis_events",
        _number("seq", primary_key=True),
        _text("dedupe_key"),
        _text("forecast_id"),
        _text("status", 16),
        _number("at_us"),
        _number("recorded_us"),
        _text("reason"),
        _text("detail"),
        _of_the_same("forecast_id", "alert_forecasts"),
        sa.UniqueConstraint("organisation_id", "dedupe_key", name="uq_alert_thesis_dedupe_key"),
    )
    op.create_index(
        "ix_alert_thesis_forecast",
        "alert_thesis_events",
        ["organisation_id", "forecast_id", "seq"],
    )
    _table(
        "alert_model_states",
        _number("seq", primary_key=True),
        _text("model_version"),
        _flag("horizon_sessions"),
        _flag("is_sample"),
        _text("state", 16),
        _number("at_us"),
        _text("actor"),
        _text("reason"),
        _text("measures"),
    )
    op.create_index(
        "ix_alert_model_states_model",
        "alert_model_states",
        ["organisation_id", "model_version", "horizon_sessions", "is_sample", "seq"],
    )
    _table(
        "alert_audit",
        _number("seq", primary_key=True),
        _number("at_us"),
        _text("actor"),
        _text("action"),
        _text("object_id"),
        _text("detail"),
        _text("prev_hash", 64),
        _text("hash", 64),
    )
    op.create_index("ix_alert_audit_object", "alert_audit", ["organisation_id", "object_id", "seq"])


def _postgres_only() -> None:
    # A number that is given is kept, so a copy has the numbers of the original.
    op.execute(
        """
        CREATE FUNCTION number_alerts() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, public, pg_temp AS $$
        DECLARE
            given bigint;
        BEGIN
            INSERT INTO alert_numbers AS n (organisation_id, kind, last)
            VALUES (NEW.organisation_id, TG_ARGV[0], COALESCE(NEW.seq, 1))
            ON CONFLICT (organisation_id, kind)
                DO UPDATE SET last = GREATEST(n.last, COALESCE(NEW.seq, n.last + 1))
            RETURNING n.last INTO given;
            NEW.seq := COALESCE(NEW.seq, given);
            RETURN NEW;
        END $$
        """
    )
    for table in _NUMBERED:
        op.execute(
            f"CREATE TRIGGER {table}_number BEFORE INSERT ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION number_alerts('{_VIEWS[table][0]}')"
        )
    for table in _APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE "
            f"ON {table} FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()"
        )
    op.execute("CREATE SCHEMA IF NOT EXISTS alerts")
    # Only the API checks and sends. No other process may read these.
    op.execute("GRANT USAGE ON SCHEMA alerts TO harness_api")
    for table, (name, columns) in _VIEWS.items():
        rights = "SELECT, INSERT" if table in _APPEND_ONLY else "SELECT, INSERT, UPDATE, DELETE"
        op.execute(
            f"CREATE VIEW alerts.{name} AS SELECT {columns} FROM public.{table} "  # noqa: S608
            f"WHERE organisation_id = {_OURS} WITH LOCAL CHECK OPTION"
        )
        op.execute(f"GRANT {rights} ON alerts.{name}, public.{table} TO harness_api")
        isolate(table)
    op.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO harness_api")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP SCHEMA alerts CASCADE")
    for table in reversed(_VIEWS):
        op.drop_table(table)
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION number_alerts()")
