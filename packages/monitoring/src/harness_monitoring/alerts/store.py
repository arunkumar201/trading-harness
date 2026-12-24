"""Saves rules, their state, firings and bars."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from ..chain import canonical_json
from ..clock import Clock, from_us, to_us
from ..db import NO_LIMIT, Row, Storage
from ..ops.audit import AuditLog
from .bars import Bar
from .rules import AlertSpec, Interval

RuleStatus = Literal["active", "paused", "done", "archived"]


class UnknownAlertError(LookupError):
    """No alert rule has this id."""


class AlertLimitError(ValueError):
    """Too many rules. The limit keeps the time spent on each quote bounded."""


class AlertExpiredError(ValueError):
    """The rule's end time has passed."""


@dataclass(frozen=True, slots=True)
class StoredRule:
    rule_id: str
    revision: int
    status: RuleStatus
    spec: AlertSpec
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class RuleState:
    armed: bool = True
    episode: int = 0
    last_fired_at: datetime | None = None
    changed_at: datetime | None = None
    """The market time of the look that last moved this state."""


@dataclass(frozen=True, slots=True)
class Firing:
    firing_id: str
    rule_id: str
    instrument_id: str | None
    fired_at: datetime
    market_at: datetime
    is_sample: bool
    title: str
    body: str
    detail: str
    """JSON."""


class AlertStore:
    """``audit`` must use the same ``Storage`` object, so both rows commit together."""

    def __init__(
        self,
        db: Storage,
        clock: Clock,
        audit: AuditLog,
        *,
        max_active: int = 5_000,
        max_per_instrument: int = 200,
    ) -> None:
        self.db = db
        self._clock = clock
        self._audit = audit
        self._max_active = max_active
        self._max_per_instrument = max_per_instrument

    # --- rules

    def create(self, spec: AlertSpec, actor: str) -> StoredRule:
        """Save a rule. An active rule with the same content is returned instead of a copy."""
        # Rules saved before these fields existed have no such key, and must still match.
        unset: dict[str, Any] = {f: True for f in ("quiet", "message") if getattr(spec, f) is None}
        if getattr(spec.trigger, "slow_period", None) is None:
            unset["trigger"] = {"slow_period"}
        body = canonical_json(spec.model_dump(mode="json", exclude=unset))
        with self.db.transaction(durable=True):
            same = self.db.one(
                "SELECT * FROM alert_rules WHERE status='active' AND spec=?", (body,)
            )
            if same is not None:
                return _rule(same)
            self._check_limits(spec)
            rule_id = uuid.uuid4().hex
            now = to_us(self._clock.now())
            self.db.execute(
                "INSERT INTO alert_rules VALUES (?,1,'active',?,?,?)", (rule_id, body, now, now)
            )
            self._audit.record(actor, "alert.created", rule_id, {"spec": body})
            return self.require(rule_id)

    def pause(self, rule_id: str, actor: str) -> StoredRule:
        with self.db.transaction(durable=True):
            if self._open(rule_id).status == "active":
                self._set(rule_id, "paused")
                self._audit.record(actor, "alert.paused", rule_id)
            return self.require(rule_id)

    def resume(self, rule_id: str, actor: str) -> StoredRule:
        """Switch a paused or finished rule back on. A finished one starts fresh."""
        with self.db.transaction(durable=True):
            rule = self._open(rule_id)
            if rule.status != "active":
                expires = rule.spec.expires_at
                if expires is not None and expires <= self._clock.now():
                    raise AlertExpiredError("that alert's end time has passed; create a new one")
                self._check_limits(rule.spec)
                self._set(rule_id, "active", bump=rule.status == "done")
                self._audit.record(actor, "alert.resumed", rule_id)
            return self.require(rule_id)

    def archive(self, rule_id: str, actor: str) -> None:
        """Remove a rule from use. Its history stays."""
        with self.db.transaction(durable=True):
            if self.require(rule_id).status != "archived":
                self._set(rule_id, "archived")
                self._audit.record(actor, "alert.archived", rule_id)

    def finish(self, rule_id: str, reason: str) -> None:
        """Mark a rule as done, inside the caller's transaction."""
        self._set(rule_id, "done")
        self._audit.record("alert-engine", "alert.done", rule_id, {"reason": reason})

    def get(self, rule_id: str) -> StoredRule | None:
        row = self.db.one("SELECT * FROM alert_rules WHERE rule_id=?", (rule_id,))
        return None if row is None else _rule(row)

    def require(self, rule_id: str) -> StoredRule:
        found = self.get(rule_id)
        if found is None:
            raise UnknownAlertError(f"no alert {rule_id}")
        return found

    def list(
        self,
        *,
        status: RuleStatus | None = None,
        instrument_id: str | None = None,
        limit: int | None = 200,
    ) -> tuple[StoredRule, ...]:
        """Newest first. Archived rules show only when asked for."""
        rows = self.db.all(
            "SELECT * FROM alert_rules WHERE (status=?1 OR ?1 IS NULL AND status!='archived')"
            " AND (instrument_id=?2 OR ?2 IS NULL)"
            " ORDER BY created_us DESC, rowid DESC LIMIT ?3",
            (status, instrument_id, NO_LIMIT if limit is None else limit),
        )
        return tuple(_rule(r) for r in rows)

    def active_revisions(self) -> dict[str, int]:
        rows = self.db.all("SELECT rule_id, revision FROM alert_rules WHERE status='active'")
        return {r["rule_id"]: r["revision"] for r in rows}

    def _open(self, rule_id: str) -> StoredRule:
        rule = self.require(rule_id)
        if rule.status == "archived":
            raise UnknownAlertError(f"alert {rule_id} was deleted")
        return rule

    def _set(self, rule_id: str, status: RuleStatus, *, bump: bool = False) -> None:
        self.db.execute(
            "UPDATE alert_rules SET status=?, revision=revision+?, updated_us=? WHERE rule_id=?",
            (status, int(bump), to_us(self._clock.now()), rule_id),
        )

    def _check_limits(self, spec: AlertSpec) -> None:
        row = self.db.one(
            "SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN instrument_id=?1"
            " OR (instrument_id IS NULL AND ?1 IS NULL) THEN 1 ELSE 0 END),0) AS same"
            " FROM alert_rules WHERE status='active'",
            (spec.instrument_id,),
        )
        if row is None:
            return
        if row["n"] >= self._max_active:
            raise AlertLimitError(f"there are already {self._max_active} active alerts")
        if row["same"] >= self._max_per_instrument:
            raise AlertLimitError(
                f"there are already {self._max_per_instrument} active alerts"
                f" for {spec.instrument_id or 'any instrument'}"
            )

    # --- state and firings

    def state(self, rule_id: str, revision: int, is_sample: bool) -> RuleState | None:
        """None when this revision of the rule has no saved state yet."""
        row = self.db.one(
            "SELECT * FROM alert_state WHERE rule_id=? AND is_sample=? AND revision=?",
            (rule_id, int(is_sample), revision),
        )
        if row is None:
            return None
        fired, changed = row["last_fired_us"], row["changed_us"]
        return RuleState(
            armed=bool(row["armed"]),
            episode=row["episode"],
            last_fired_at=None if fired is None else from_us(fired),
            changed_at=None if changed is None else from_us(changed),
        )

    def save_state(self, rule_id: str, revision: int, is_sample: bool, state: RuleState) -> None:
        """Call it inside a transaction."""
        fired, changed = state.last_fired_at, state.changed_at
        values = (
            revision,
            int(state.armed),
            state.episode,
            None if fired is None else to_us(fired),
            None if changed is None else to_us(changed),
            rule_id,
            int(is_sample),
        )
        if not self.db.execute(
            "UPDATE alert_state SET revision=?, armed=?, episode=?, last_fired_us=?, changed_us=?"
            " WHERE rule_id=? AND is_sample=?",
            values,
        ):
            self.db.execute(
                "INSERT INTO alert_state(revision,armed,episode,last_fired_us,changed_us,rule_id,"
                "is_sample) VALUES (?,?,?,?,?,?,?)",
                values,
            )

    def is_current(self, rule_id: str, revision: int) -> bool:
        row = self.db.one(
            "SELECT 1 FROM alert_rules WHERE rule_id=? AND revision=? AND status='active'",
            (rule_id, revision),
        )
        return row is not None

    def add_firing(self, firing: Firing, dedupe_key: str) -> bool:
        """False when this occurrence is already saved."""
        added = self.db.execute(
            "INSERT INTO alert_firings VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
            (
                firing.firing_id,
                dedupe_key,
                firing.rule_id,
                firing.instrument_id,
                to_us(firing.fired_at),
                to_us(firing.market_at),
                int(firing.is_sample),
                firing.title,
                firing.body,
                firing.detail,
            ),
        )
        return added == 1

    def firings(self, *, rule_id: str | None = None, limit: int = 100) -> tuple[Firing, ...]:
        """Newest first."""
        rows = self.db.all(
            "SELECT * FROM alert_firings WHERE (rule_id=?1 OR ?1 IS NULL)"
            " ORDER BY rowid DESC LIMIT ?2",
            (rule_id, limit),
        )
        return tuple(_firing(r) for r in rows)

    # --- bars

    def save_bars(
        self, instrument_id: str, interval: Interval, is_sample: bool, bars: Iterable[Bar]
    ) -> None:
        """A bar that is already saved is left as it is."""
        rows: Sequence[Sequence[Any]] = [
            (instrument_id, interval.value, int(is_sample), to_us(b.start), str(b.close), b.volume)
            for b in bars
        ]
        with self.db.transaction():
            self.db.executemany(
                "INSERT INTO bars VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING", rows
            )

    def replace_bars(
        self, instrument_id: str, interval: Interval, is_sample: bool, bars: Sequence[Bar]
    ) -> None:
        """Replace everything saved up to the last of ``bars``. After a split or a bonus, older
        prices are on another scale, so none of them may stay."""
        if not bars:
            return
        with self.db.transaction():
            self.db.execute(
                "DELETE FROM bars WHERE instrument_id=? AND interval=? AND is_sample=?"
                " AND start_us<=?",
                (instrument_id, interval.value, int(is_sample), to_us(max(b.start for b in bars))),
            )
            self.save_bars(instrument_id, interval, is_sample, bars)

    def bars(
        self, instrument_id: str, interval: Interval, is_sample: bool, limit: int
    ) -> tuple[Bar, ...]:
        """The newest ``limit`` bars, oldest first."""
        rows = self.db.all(
            "SELECT * FROM bars WHERE instrument_id=? AND interval=? AND is_sample=?"
            " ORDER BY start_us DESC LIMIT ?",
            (instrument_id, interval.value, int(is_sample), limit),
        )
        return tuple(
            Bar(from_us(r["start_us"]), Decimal(r["close"]), r["volume"]) for r in reversed(rows)
        )

    def prune_bars(self, before: datetime) -> int:
        """Drop old short bars. Hourly and daily ones are few, and long averages need them."""
        return self.db.execute(
            "DELETE FROM bars WHERE interval NOT IN ('1h','1d') AND start_us<?", (to_us(before),)
        )


def _rule(row: Row) -> StoredRule:
    return StoredRule(
        rule_id=row["rule_id"],
        revision=row["revision"],
        status=row["status"],
        spec=AlertSpec.model_validate_json(row["spec"]),
        created_at=from_us(row["created_us"]),
        updated_at=from_us(row["updated_us"]),
    )


def _firing(row: Row) -> Firing:
    return Firing(
        firing_id=row["firing_id"],
        rule_id=row["rule_id"],
        instrument_id=row["instrument_id"],
        fired_at=from_us(row["fired_us"]),
        market_at=from_us(row["market_us"]),
        is_sample=bool(row["is_sample"]),
        title=row["title"],
        body=row["body"],
        detail=row["detail"],
    )
