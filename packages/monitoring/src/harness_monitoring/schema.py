"""Database schema. Add a new tuple to ``MIGRATIONS``; never edit one that has shipped."""

from __future__ import annotations


def _append_only(table: str) -> tuple[str, str]:
    """Triggers that make the database itself refuse to change or remove a row."""
    return (
        f"""CREATE TRIGGER {table}_no_update BEFORE UPDATE ON {table}
            BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END""",
        f"""CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table}
            BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END""",
    )


_V1: tuple[str, ...] = (
    # --- alerts
    """CREATE TABLE alert_rules (
        rule_id TEXT PRIMARY KEY,
        revision INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('active','paused','done','archived')),
        spec TEXT NOT NULL,
        created_us INTEGER NOT NULL,
        updated_us INTEGER NOT NULL
    ) STRICT""",
    "CREATE INDEX alert_rules_status ON alert_rules(status)",
    """CREATE TABLE alert_state (
        rule_id TEXT NOT NULL REFERENCES alert_rules(rule_id),
        is_sample INTEGER NOT NULL,
        revision INTEGER NOT NULL,
        armed INTEGER NOT NULL,
        episode INTEGER NOT NULL,
        last_fired_us INTEGER,
        PRIMARY KEY (rule_id, is_sample)
    ) STRICT""",
    """CREATE TABLE alert_firings (
        firing_id TEXT PRIMARY KEY,
        dedupe_key TEXT NOT NULL UNIQUE,
        rule_id TEXT NOT NULL REFERENCES alert_rules(rule_id),
        instrument_id TEXT,
        fired_us INTEGER NOT NULL,
        market_us INTEGER NOT NULL,
        is_sample INTEGER NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        detail TEXT NOT NULL
    ) STRICT""",
    "CREATE INDEX alert_firings_rule ON alert_firings(rule_id, fired_us)",
    """CREATE TABLE bars (
        instrument_id TEXT NOT NULL,
        interval TEXT NOT NULL,
        is_sample INTEGER NOT NULL,
        start_us INTEGER NOT NULL,
        close TEXT NOT NULL,
        volume INTEGER,
        PRIMARY KEY (instrument_id, interval, is_sample, start_us)
    ) STRICT, WITHOUT ROWID""",
    # --- notifications: an outbox written in the same transaction as the firing
    """CREATE TABLE notifications (
        notification_id TEXT PRIMARY KEY,
        dedupe_key TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        severity TEXT NOT NULL CHECK (severity IN ('info','warning','critical')),
        instrument_id TEXT,
        ref_id TEXT,
        is_sample INTEGER NOT NULL,
        created_us INTEGER NOT NULL
    ) STRICT""",
    """CREATE TABLE deliveries (
        notification_id TEXT NOT NULL REFERENCES notifications(notification_id),
        channel TEXT NOT NULL,
        status TEXT NOT NULL
            CHECK (status IN ('pending','sending','sent','skipped','dead')),
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_us INTEGER NOT NULL,
        lease_until_us INTEGER,
        last_error TEXT,
        updated_us INTEGER NOT NULL,
        PRIMARY KEY (notification_id, channel)
    ) STRICT""",
    "CREATE INDEX deliveries_due ON deliveries(status, next_attempt_us)",
    """CREATE TABLE inbox (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        notification_id TEXT NOT NULL UNIQUE REFERENCES notifications(notification_id),
        delivered_us INTEGER NOT NULL,
        read_us INTEGER
    ) STRICT""",
    # --- forecasts
    """CREATE TABLE forecasts (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        forecast_id TEXT NOT NULL UNIQUE,
        instrument_id TEXT NOT NULL,
        model_version TEXT NOT NULL,
        decision TEXT NOT NULL CHECK (decision IN ('accepted','rejected')),
        made_us INTEGER NOT NULL,
        recorded_us INTEGER NOT NULL,
        base_day TEXT NOT NULL,
        target_day TEXT NOT NULL,
        late INTEGER NOT NULL,
        is_sample INTEGER NOT NULL,
        payload TEXT NOT NULL,
        prev_hash TEXT NOT NULL,
        hash TEXT NOT NULL
    ) STRICT""",
    "CREATE INDEX forecasts_target ON forecasts(target_day)",
    "CREATE INDEX forecasts_instrument ON forecasts(instrument_id, made_us)",
    *_append_only("forecasts"),
    """CREATE TABLE forecast_outcomes (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        forecast_id TEXT NOT NULL REFERENCES forecasts(forecast_id),
        revision INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('scored','unresolved')),
        evaluated_us INTEGER NOT NULL,
        payload TEXT NOT NULL,
        UNIQUE (forecast_id, revision)
    ) STRICT""",
    *_append_only("forecast_outcomes"),
    """CREATE TABLE thesis_events (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        dedupe_key TEXT NOT NULL UNIQUE,
        forecast_id TEXT NOT NULL REFERENCES forecasts(forecast_id),
        status TEXT NOT NULL CHECK (status IN ('weakened','broken')),
        at_us INTEGER NOT NULL,
        recorded_us INTEGER NOT NULL,
        reason TEXT NOT NULL,
        detail TEXT NOT NULL
    ) STRICT""",
    "CREATE INDEX thesis_events_forecast ON thesis_events(forecast_id, seq)",
    *_append_only("thesis_events"),
    # --- audit
    """CREATE TABLE audit_log (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        at_us INTEGER NOT NULL,
        actor TEXT NOT NULL,
        action TEXT NOT NULL,
        object_id TEXT NOT NULL,
        detail TEXT NOT NULL,
        prev_hash TEXT NOT NULL,
        hash TEXT NOT NULL
    ) STRICT""",
    *_append_only("audit_log"),
)

_V2: tuple[str, ...] = (
    # When a rule's state last moved. A quote from before it was already judged.
    "ALTER TABLE alert_state ADD COLUMN changed_us INTEGER",
)

_V3: tuple[str, ...] = (
    # One row for each change. The newest row is the state now.
    """CREATE TABLE model_states (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        model_version TEXT NOT NULL,
        horizon_sessions INTEGER NOT NULL,
        is_sample INTEGER NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('healthy','watch','stop_using')),
        at_us INTEGER NOT NULL,
        actor TEXT NOT NULL,
        reason TEXT NOT NULL,
        measures TEXT NOT NULL
    ) STRICT""",
    "CREATE INDEX model_states_model"
    " ON model_states(model_version, horizon_sessions, is_sample, seq)",
    *_append_only("model_states"),
)

_V4: tuple[str, ...] = (
    # News and filings that the alerts already had. An empty id says when a source was first read.
    """CREATE TABLE seen_events (
        source TEXT NOT NULL,
        event_id TEXT NOT NULL,
        seen_us INTEGER NOT NULL,
        PRIMARY KEY (source, event_id)
    ) STRICT, WITHOUT ROWID""",
)

_V5: tuple[str, ...] = (
    # Read out of ``spec`` by the database, so that no query needs SQLite's own JSON functions.
    "ALTER TABLE alert_rules ADD COLUMN instrument_id TEXT"
    " GENERATED ALWAYS AS (spec->>'instrument_id') VIRTUAL",
)

MIGRATIONS: tuple[tuple[str, ...], ...] = (_V1, _V2, _V3, _V4, _V5)
