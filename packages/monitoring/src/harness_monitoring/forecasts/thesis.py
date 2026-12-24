"""Watches open forecasts and says when the reason behind one no longer holds.

Memory holds what is needed to answer "does this quote matter?" without the database. Only when a
condition trips does the monitor open a transaction, read the stored state again and add a row. So
a second process or a restart can't record the same change twice.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from ..calendar import TradingCalendar
from ..chain import canonical_json
from ..clock import Clock, from_us, to_us
from ..db import Row, Storage
from ..ops.audit import AuditLog
from ..ops.metrics import Metrics
from ..types import MarketEvent, Quote
from .ledger import ForecastLedger, StoredForecast
from .models import AdverseMove, ContraryEvent, Decision, Direction, ForecastRecord, PriceBreak

ACTOR = "thesis-monitor"
_HEADLINE_LIMIT = 300
_SUDDEN = Decimal("0.15")
"""A price first seen this far past a limit jumped there. A 1:4 bonus lands about 17 percent past
a 3 percent limit, and nothing but the record of splits and bonuses tells it from a fall."""

ShareRatio = Callable[[str, date, date], Decimal | None]
"""``PriceHistory.share_ratio``."""

log = logging.getLogger(__name__)

ChangeStatus = Literal["weakened", "broken"]
ThesisStatus = Literal["intact", "weakened", "broken", "not_tracked"]


@dataclass(frozen=True, slots=True)
class ThesisChange:
    forecast_id: str
    instrument_id: str
    status: ChangeStatus
    at: datetime
    """When the market showed it."""
    recorded_at: datetime
    reason: str
    """Plain English, written by us. Outside text such as a headline is only in ``detail``."""
    detail: dict[str, Any]
    dedupe_key: str
    is_sample: bool


@dataclass(frozen=True, slots=True)
class _Trigger:
    """One price that breaks one forecast."""

    below: bool
    inclusive: bool
    level: Decimal
    watch: _Watch
    condition: PriceBreak | AdverseMove

    def hit_by(self, price: Decimal) -> bool:
        if price == self.level:
            return self.inclusive
        return (price < self.level) is self.below

    def far_past(self, price: Decimal) -> bool:
        """Too far past the level to have traded there step by step."""
        return abs(price / self.level - 1) > _SUDDEN


@dataclass(frozen=True, slots=True)
class _State:
    """What the database says has already happened to one forecast."""

    broken: bool = False
    weakened: bool = False
    contrary_events: frozenset[str] = frozenset()
    retracted: frozenset[str] = frozenset()
    jumped_on: date | None = None
    """The day a price too far past a limit to trust was reported."""


@dataclass(slots=True, eq=False)
class _Watch:
    stored: StoredForecast
    state: _State
    ratio: Decimal | None = None
    """Shares now for each one when the forecast was made. None when nobody knows."""


@dataclass(frozen=True, slots=True)
class _Verdict:
    status: ChangeStatus
    reason: str
    detail: dict[str, Any]
    dedupe: tuple[str, ...]


_Key = tuple[str, bool]
"""Instrument (or evidence) id, and whether the data is sample data."""


@dataclass(slots=True)
class _Index:
    triggers: dict[_Key, tuple[_Trigger, ...]] = field(default_factory=dict)
    by_instrument: defaultdict[_Key, list[_Watch]] = field(
        default_factory=lambda: defaultdict(list)
    )
    by_evidence: defaultdict[_Key, list[_Watch]] = field(default_factory=lambda: defaultdict(list))

    def add(self, watch: _Watch) -> None:
        forecast = watch.stored.forecast
        key = (forecast.instrument_id, forecast.is_sample)
        self.by_instrument[key].append(watch)
        for evidence_id in set(forecast.thesis.evidence_ids):
            self.by_evidence[evidence_id, forecast.is_sample].append(watch)
        self.triggers[key] = (*self.triggers.get(key, ()), *_triggers(watch))

    def drop(self, watch: _Watch) -> None:
        forecast = watch.stored.forecast
        key = (forecast.instrument_id, forecast.is_sample)
        self.triggers[key] = tuple(t for t in self.triggers.get(key, ()) if t.watch is not watch)
        self.by_instrument[key] = [w for w in self.by_instrument[key] if w is not watch]
        for evidence_id in set(forecast.thesis.evidence_ids):
            evidence_key = (evidence_id, forecast.is_sample)
            self.by_evidence[evidence_key] = [
                w for w in self.by_evidence[evidence_key] if w is not watch
            ]


class ThesisMonitor:
    """Tracks accepted forecasts until they break or their target session closes.

    ``on_change`` runs inside the transaction that saves the change, so a notification written
    there is saved with it or not at all. If it raises, nothing is saved, and the next quote or a
    repeat of the event tries again. Don't call ``on_quote`` or ``on_event`` inside a transaction
    of your own: a rollback there would leave the memory ahead of the database.

    Call it from one thread. Several processes may each run a monitor on the same file.
    """

    def __init__(
        self,
        db: Storage,
        ledger: ForecastLedger,
        calendar: TradingCalendar,
        clock: Clock,
        audit: AuditLog,
        metrics: Metrics,
        *,
        on_change: Callable[[ThesisChange], None] | None = None,
        share_ratio: ShareRatio | None = None,
        standby: bool = False,
    ) -> None:
        """On ``standby`` it watches nothing until ``refresh``."""
        self._db = db
        self._ledger = ledger
        self._calendar = calendar
        self._clock = clock
        self._audit = audit
        self._metrics = metrics
        self._on_change = on_change
        self._share_ratio = share_ratio
        self._index = _Index()
        if not standby:
            self.refresh()

    def refresh(self) -> None:
        """Load the open forecasts again. Call it after a new forecast and once a session."""
        index = _Index()
        today = self._calendar.local_date(self._clock.now())
        for stored in self._ledger.list(decision=Decision.ACCEPTED, is_open=True, limit=None):
            state = self._load_state(stored.forecast.forecast_id)
            if not state.broken:
                index.add(_Watch(stored, state, self._ratio(stored, today)))
        self._index = index

    def _ratio(self, stored: StoredForecast, today: date) -> Decimal | None:
        if self._share_ratio is None:
            return None
        forecast = stored.forecast
        try:
            return self._share_ratio(forecast.instrument_id, forecast.base_day, today)
        except Exception as error:  # A source that is down must not stop the check.
            log.warning("no share actions for %s: %s", forecast.instrument_id, type(error).__name__)
            return None

    def on_quote(self, quote: Quote) -> list[ThesisChange]:
        """Check one fresh quote. No database access unless a condition trips."""
        price = quote.price
        tripped = [
            t
            for t in self._index.triggers.get((quote.instrument_id, quote.is_sample), ())
            if t.hit_by(price)
        ]
        if not tripped:
            return []
        first: dict[str, _Trigger] = {}
        # A jump that can't be trusted outweighs a limit that it also happens to be near.
        for trigger in sorted(tripped, key=lambda t: not t.far_past(price)):
            first.setdefault(trigger.watch.stored.forecast.forecast_id, trigger)
        at = quote.exchange_ts
        day = self._calendar.local_date(at)

        return self._apply(
            [(t.watch, at) for t in first.values() if at >= t.watch.stored.forecast.made_at],
            lambda watch, state: _price_verdict(
                first[watch.stored.forecast.forecast_id], quote, state, day
            ),
        )

    def on_event(self, event: MarketEvent) -> list[ThesisChange]:
        """Check one market event against the open forecasts it touches."""
        index, sample = self._index, event.is_sample
        touched: dict[str, _Watch] = {}
        for instrument_id in event.instruments:
            for watch in index.by_instrument.get((instrument_id, sample), ()):
                touched[watch.stored.forecast.forecast_id] = watch
        for evidence_id in event.retracts:
            for watch in index.by_evidence.get((evidence_id, sample), ()):
                touched[watch.stored.forecast.forecast_id] = watch
        news: list[tuple[_Watch, datetime]] = []
        for watch in touched.values():
            made_at = watch.stored.forecast.made_at
            at = event.received_at if event.received_at > made_at else event.occurred_at
            if at > made_at:  # Otherwise the forecast could already take it into account.
                news.append((watch, at))
        return self._apply(news, lambda watch, state: _event_verdict(watch, state, event))

    def history(self, forecast_id: str) -> tuple[ThesisChange, ...]:
        """Oldest first."""
        stored = self._ledger.require(forecast_id)
        return tuple(_change_from_row(row, stored) for row in self._rows(forecast_id))

    def status(self, forecast_id: str) -> ThesisStatus:
        """From the database, so it is right for closed forecasts and other processes too."""
        stored = self._ledger.require(forecast_id)
        if stored.forecast.decision is Decision.REJECTED:
            return "not_tracked"
        state = self._load_state(forecast_id)
        if state.broken:
            return "broken"
        return "weakened" if state.weakened else "intact"

    def _apply(
        self,
        watches: Iterable[tuple[_Watch, datetime]],
        judge: Callable[[_Watch, _State], _Verdict | None],
    ) -> list[ThesisChange]:
        now = self._clock.now()
        candidates = []
        for watch, at in watches:
            if watch.stored.is_over(now, self._calendar):
                self._index.drop(watch)
            elif (
                not watch.stored.is_over(at, self._calendar)
                and judge(watch, watch.state) is not None
            ):
                candidates.append((watch, at))
        if not candidates:
            return []

        changes: list[ThesisChange] = []
        with self._db.transaction(durable=True):
            for watch, at in candidates:
                state = self._load_state(watch.stored.forecast.forecast_id)
                verdict = None if state.broken else judge(watch, state)
                if verdict is not None:
                    changes.append(self._save(watch.stored, verdict, at, now))
            states = [self._load_state(w.stored.forecast.forecast_id) for w, _ in candidates]
        for (watch, _), state in zip(candidates, states, strict=True):
            watch.state = state
            if state.broken:
                self._index.drop(watch)
        for change in changes:
            self._metrics.thesis_changes.labels(change.status).inc()
        return changes

    def _save(
        self, stored: StoredForecast, verdict: _Verdict, at: datetime, now: datetime
    ) -> ThesisChange:
        forecast = stored.forecast
        change = ThesisChange(
            forecast_id=forecast.forecast_id,
            instrument_id=forecast.instrument_id,
            status=verdict.status,
            at=at,
            recorded_at=now,
            reason=verdict.reason,
            detail=verdict.detail,
            dedupe_key=canonical_json([forecast.forecast_id, verdict.status, *verdict.dedupe]),
            is_sample=forecast.is_sample,
        )
        self._db.execute(
            "INSERT INTO thesis_events(dedupe_key,forecast_id,status,at_us,recorded_us,reason,"
            "detail) VALUES (?,?,?,?,?,?,?)",
            (
                change.dedupe_key,
                change.forecast_id,
                change.status,
                to_us(at),
                to_us(now),
                change.reason,
                canonical_json(change.detail),
            ),
        )
        self._audit.record(
            ACTOR, f"thesis.{change.status}", change.forecast_id, {"reason": change.reason}
        )
        if self._on_change is not None:
            self._on_change(change)
        return change

    def _rows(self, forecast_id: str) -> Sequence[Row]:
        return self._db.all(
            "SELECT * FROM thesis_events WHERE forecast_id=? ORDER BY seq", (forecast_id,)
        )

    def _load_state(self, forecast_id: str) -> _State:
        rows = self._rows(forecast_id)
        details = [json.loads(row["detail"]) for row in rows]
        return _State(
            broken=any(row["status"] == "broken" for row in rows),
            weakened=bool(rows),
            contrary_events=frozenset(d["event_id"] for d in details if d.get("contrary")),
            retracted=frozenset(e for d in details for e in d.get("retracted", ())),
            jumped_on=next(
                (
                    self._calendar.local_date(from_us(row["at_us"]))
                    for row, detail in zip(rows, details, strict=True)
                    if detail.get("jumped")
                ),
                None,
            ),
        )


def _triggers(watch: _Watch) -> Iterable[_Trigger]:
    forecast = watch.stored.forecast
    scale = watch.ratio or Decimal(1)  # Limits are moved onto the scale that prices have today.
    reference = forecast.reference_price / scale
    for condition in forecast.thesis.conditions:
        if isinstance(condition, PriceBreak):
            below = condition.side == "below"
            yield _Trigger(below, False, condition.level / scale, watch, condition)
        elif isinstance(condition, AdverseMove):
            distance = reference * Decimal(str(condition.pct)) / 100
            if forecast.direction is not Direction.BEARISH:
                yield _Trigger(True, True, reference - distance, watch, condition)
            if forecast.direction is not Direction.BULLISH:
                yield _Trigger(False, True, reference + distance, watch, condition)


def _price_verdict(trigger: _Trigger, quote: Quote, state: _State, day: date) -> _Verdict | None:
    forecast = trigger.watch.stored.forecast
    condition = trigger.condition
    ratio = trigger.watch.ratio or Decimal(1)
    if isinstance(condition, PriceBreak):
        reason = f"The price {quote.price} is {condition.side} the limit of {condition.level}."
    else:
        move = float(quote.price * ratio / forecast.reference_price - 1) * 100
        reason = (
            f"The price {quote.price} is {move:+.2f}% from the reference price"
            f" {forecast.reference_price}, against the {forecast.direction.value} view"
            f" (limit {condition.pct:g}%)."
        )
    detail = {
        "condition": condition.model_dump(mode="json"),
        "price": str(quote.price),
        "source": quote.source,
        "evidence": [],
    }
    if ratio != 1:
        reason += f" Each share of then is {ratio.normalize():f} now, which is allowed for."
    if not trigger.far_past(quote.price):
        return _Verdict("broken", reason, detail, ())
    # "broken" can't be taken back, and a bonus or a split not yet on record looks just like this.
    if state.jumped_on is None:
        reason += " It got there in one jump, which may be a split or a bonus, so check it."
        return _Verdict("weakened", reason, detail | {"jumped": True}, ("jumped",))
    if trigger.watch.ratio is None or day <= state.jumped_on:
        return None
    reason += " A session later it is still there, and no split or bonus is on record."
    return _Verdict("broken", reason, detail, ())


def _event_verdict(watch: _Watch, state: _State, event: MarketEvent) -> _Verdict | None:
    forecast = watch.stored.forecast
    # One event is one weakening. If it is confirmed later, it may still break the thesis.
    contrary = _is_contrary(forecast, event) and (
        event.verified or event.event_id not in state.contrary_events
    )
    evidence = set(forecast.thesis.evidence_ids)
    gone = (evidence & set(event.retracts)) - state.retracted
    if not contrary and not gone:
        return None

    all_gone = bool(gone) and evidence <= state.retracted | gone
    reasons = []
    if contrary:
        kind = "A confirmed" if event.verified else "An unconfirmed"
        reasons.append(
            f"{kind} event goes against the {forecast.direction.value} view"
            f" (impact {event.impact:+.2f}, severity {event.severity:.2f})."
        )
    if all_gone:
        reasons.append("All the evidence behind this forecast has been withdrawn.")
    elif gone:
        reasons.append(f"{len(gone)} of {len(evidence)} pieces of evidence were withdrawn.")
    detail = {
        "event_id": event.event_id,
        "event_kind": event.kind,
        "headline": _storable(event.headline[:_HEADLINE_LIMIT]),
        "source": event.source,
        "verified": event.verified,
        "contrary": contrary,
        "retracted": sorted(gone),
        "evidence": [event.event_id],
        "price": None,
    }
    if all_gone or (contrary and event.verified):
        return _Verdict("broken", " ".join(reasons), detail, ())
    return _Verdict("weakened", " ".join(reasons), detail, (event.event_id, *sorted(gone)))


def _is_contrary(forecast: ForecastRecord, event: MarketEvent) -> bool:
    impact = event.impact
    if not impact or forecast.instrument_id not in event.instruments:
        return False
    match forecast.direction:
        case Direction.BULLISH:
            against = -impact
        case Direction.BEARISH:
            against = impact
        case Direction.NEUTRAL:
            against = abs(impact)
    return against > 0 and any(
        isinstance(c, ContraryEvent)
        and event.severity >= c.min_severity
        and against >= c.min_impact
        and (c.kinds is None or event.kind in c.kinds)
        for c in forecast.thesis.conditions
    )


def _change_from_row(row: Row, stored: StoredForecast) -> ThesisChange:
    return ThesisChange(
        forecast_id=row["forecast_id"],
        instrument_id=stored.forecast.instrument_id,
        status=row["status"],
        at=from_us(row["at_us"]),
        recorded_at=from_us(row["recorded_us"]),
        reason=row["reason"],
        detail=json.loads(row["detail"]),
        dedupe_key=row["dedupe_key"],
        is_sample=stored.forecast.is_sample,
    )


def _storable(text: str) -> str:
    """Outside text can hold broken Unicode, which SQLite refuses."""
    return text.encode("utf-8", "replace").decode()
