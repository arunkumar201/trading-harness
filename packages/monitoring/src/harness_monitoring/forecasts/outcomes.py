"""Compare each forecast with what the market did.

Entry and exit always come from one history reply, because a later split or dividend rescales
adjusted prices and mixing two replies would show a move that never happened. The entry price is:

* forecast made after the base session closed: the history's base-day close (``base_close``);
* made during the session, reference price inside that day's range: the reference price. It is
  exact on unadjusted history (``reference_price``). On adjusted history a small dividend
  adjustment can't be ruled out, so it is marked ``reference_price_assumed``;
* made during the session, reference price outside that day's range: the scale isn't known, so the
  base-day close is used and marked ``base_close_fallback``.

A forecast with ``entry="next_open"`` is measured as someone who acts on it after the close would
trade: bought at the next open and sold at the target close. A stock locked at its upper limit
can't be bought, so it has no result. One that is locked at its lower limit or suspended is sold at
the first later close where it can be. ``harness_prediction.labels`` trains on the same rules.

Unadjusted history can hide a split. A gap above ``MAX_UNADJUSTED_GAP`` against the reference
price, or between one close and the next open, leaves the forecast unresolved.

Nothing is guessed. A forecast whose bars are missing waits, and is saved as unresolved in the end.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

from ..calendar import TradingCalendar
from ..chain import canonical_json
from ..clock import Clock, from_us, to_us
from ..db import Database
from ..ops.metrics import Metrics
from ..types import DailyBar, DailyHistory, PriceHistory
from .ledger import ForecastLedger, StoredForecast
from .models import Direction, EntryBasis, Measurement, Outcome

MAX_UNADJUSTED_GAP = Decimal("0.20")
_LOCK_MOVE = Decimal("0.019")
"""A one-price day that moved at least this much counts as locked at a circuit limit."""

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class NotScored:
    """Why a forecast can't be scored. ``final`` means that waiting for data won't help."""

    reason: str
    final: bool = False


@dataclass(frozen=True, slots=True)
class EvaluationSummary:
    due: int
    scored: int
    unresolved: int
    pending: tuple[tuple[str, str], ...]
    """(forecast id, reason) for each one that still waits for data."""
    failed: tuple[tuple[str, str], ...]
    """(forecast id, error type) for each one whose history could not be read."""


class OutcomeEvaluator:
    def __init__(
        self,
        db: Database,
        ledger: ForecastLedger,
        calendar: TradingCalendar,
        history: PriceHistory,
        clock: Clock,
        metrics: Metrics,
        *,
        settle_delay: timedelta = timedelta(minutes=30),
        give_up_after_sessions: int = 5,
    ) -> None:
        self._db = db
        self._ledger = ledger
        self._calendar = calendar
        self._history = history
        self._clock = clock
        self._metrics = metrics
        self._settle_delay = settle_delay
        self._give_up_after = give_up_after_sessions

    def run(self, *, retry_unresolved: bool = False) -> EvaluationSummary:
        """Evaluate every due forecast, accepted or rejected, that has no outcome yet.

        ``retry_unresolved`` also tries the ones given up on, for example after a data backfill.
        """
        now = self._clock.now()
        due = [s for s in self._waiting(now, retry_unresolved) if self._is_due(s, now)]
        scored = unresolved = 0
        pending: list[tuple[str, str]] = []
        failed: list[tuple[str, str]] = []
        for stored in due:
            forecast_id = stored.forecast.forecast_id
            try:
                result = self._measure(stored, now)
            except Exception as error:
                # An outage says nothing about the data, so this never counts towards giving up.
                # Only the type is kept: a vendor's message can hold a URL with an API key.
                log.warning("history failed for %s: %s", forecast_id, type(error).__name__)
                failed.append((forecast_id, type(error).__name__))
                continue
            if isinstance(result, NotScored) and not self._gives_up(stored, result, now):
                pending.append((forecast_id, result.reason))
                continue
            saved = self._save(stored, result, now)
            if saved is None:
                if isinstance(result, NotScored):
                    pending.append((forecast_id, result.reason))
                continue
            if saved.status == "scored":
                scored += 1
            else:
                unresolved += 1
        return EvaluationSummary(len(due), scored, unresolved, tuple(pending), tuple(failed))

    def re_evaluate(self, forecast_id: str) -> Outcome | None:
        """Score one forecast again after a data correction, and return its newest outcome.

        A revision is added only when the result changed. A scored outcome is never replaced by a
        missing one. A history error is raised to the caller.
        """
        stored = self._ledger.require(forecast_id)
        now = self._clock.now()
        if self._is_due(stored, now):
            result = self._measure(stored, now)
            if isinstance(result, Measurement) or self._gives_up(stored, result, now):
                self._save(stored, result, now)
        return self.latest(forecast_id)

    def latest(self, forecast_id: str) -> Outcome | None:
        revisions = self.revisions(forecast_id)
        return revisions[-1] if revisions else None

    def revisions(self, forecast_id: str) -> tuple[Outcome, ...]:
        """Oldest first."""
        rows = self._db.all(
            "SELECT *, payload AS outcome_payload FROM forecast_outcomes"
            " WHERE forecast_id=? ORDER BY revision",
            (forecast_id,),
        )
        return tuple(outcome_from_row(row) for row in rows)

    def _waiting(self, now: datetime, retry_unresolved: bool) -> list[StoredForecast]:
        rows = self._db.all(
            "SELECT f.* FROM forecasts f LEFT JOIN forecast_outcomes o"
            " ON o.forecast_id=f.forecast_id AND o.revision=(SELECT MAX(l.revision)"
            " FROM forecast_outcomes l WHERE l.forecast_id=f.forecast_id)"
            " WHERE f.target_day<=?1 AND (o.status IS NULL OR (?2 AND o.status='unresolved'))"
            " ORDER BY f.seq",
            (self._calendar.local_date(now).isoformat(), int(retry_unresolved)),
        )
        return [self._ledger.from_row(row) for row in rows]

    def _is_due(self, stored: StoredForecast, now: datetime) -> bool:
        if stored.target_close is None:
            return stored.is_over(now, self._calendar)
        return now >= stored.target_close + self._settle_delay

    def _gives_up(self, stored: StoredForecast, result: NotScored, now: datetime) -> bool:
        return result.final or self._waited_enough(stored, now)

    def _waited_enough(self, stored: StoredForecast, now: datetime) -> bool:
        last_day = self._calendar.add_sessions(stored.target_day, self._give_up_after)
        session = self._calendar.session(last_day)
        return session is not None and now >= session.close + self._settle_delay

    def _measure(self, stored: StoredForecast, now: datetime) -> Measurement | NotScored:
        forecast = stored.forecast
        if stored.target_close is None:
            return NotScored(f"the target day {stored.target_day} had no session", final=True)
        # Only finished days: today counts once its session has settled.
        end = max(stored.target_day, self._calendar.local_date(now - self._settle_delay))
        today = self._calendar.session(end)
        if end > stored.target_day and today and now < today.close + self._settle_delay:
            end -= timedelta(days=1)
        history = self._history.daily(forecast.instrument_id, forecast.base_day, end)
        base = self._calendar.session(forecast.base_day)
        return measure(
            stored,
            history,
            made_in_session=base is not None and forecast.made_at < base.close,
            sessions=self._calendar.sessions_between(forecast.base_day, stored.target_day),
            next_day=self._calendar.add_sessions(forecast.base_day, 1),
            exit_may_be_late=self._waited_enough(stored, now),
        )

    def _save(
        self, stored: StoredForecast, result: Measurement | NotScored, now: datetime
    ) -> Outcome | None:
        """Append a revision, unless what is stored is already as good."""
        forecast_id = stored.forecast.forecast_id
        with self._db.transaction(durable=True):
            current = self.latest(forecast_id)
            if current is not None and not _improves(current, result):
                return None
            scored = isinstance(result, Measurement)
            outcome = Outcome(
                forecast_id=forecast_id,
                revision=1 if current is None else current.revision + 1,
                evaluated_at=now,
                status="scored" if scored else "unresolved",
                reason=None if isinstance(result, Measurement) else result.reason,
                measurement=result if isinstance(result, Measurement) else None,
            )
            self._db.execute(
                "INSERT INTO forecast_outcomes(forecast_id,revision,status,evaluated_us,payload)"
                " VALUES (?,?,?,?,?)",
                (
                    forecast_id,
                    outcome.revision,
                    outcome.status,
                    to_us(now),
                    canonical_json(
                        outcome.model_dump(mode="json", include={"reason", "measurement"})
                    ),
                ),
            )
        self._metrics.outcomes.labels(outcome.status).inc()
        return outcome


def outcome_from_row(row: sqlite3.Row) -> Outcome:
    """Build an outcome from a row that names its payload ``outcome_payload``."""
    return Outcome.model_validate(
        {
            "forecast_id": row["forecast_id"],
            "revision": row["revision"],
            "status": row["status"],
            "evaluated_at": from_us(row["evaluated_us"]),
            **json.loads(row["outcome_payload"]),
        }
    )


def measure(
    stored: StoredForecast,
    history: DailyHistory,
    *,
    made_in_session: bool,
    sessions: int,
    next_day: date,
    exit_may_be_late: bool = False,
) -> Measurement | NotScored:
    """Score one forecast from one history reply. Pure, so each rule can be tested alone.

    ``sessions`` is the number of sessions after the base day, up to and including the target.
    ``exit_may_be_late`` accepts that a missing target bar means a suspended stock, and not data
    that is still on its way.
    """
    forecast = stored.forecast
    if history.is_sample != forecast.is_sample:
        return NotScored("sample and real data can't be mixed")
    bars = sorted(
        (b for b in history.bars if forecast.base_day <= b.day),
        key=lambda b: b.day,
    )
    if len({b.day for b in bars}) != len(bars):
        return NotScored("the history has two bars for one day")
    bad = next((b for b in bars if not _is_sane(b)), None)
    if bad is not None:
        return NotScored(f"the bar for {bad.day} has impossible prices")
    if not bars or bars[0].day != forecast.base_day:
        return NotScored(f"no bar for the base day {forecast.base_day}")
    exit_bar = _exit(bars, stored.target_day, forecast.entry == "next_open", exit_may_be_late)
    if isinstance(exit_bar, NotScored):
        return exit_bar
    bars = [b for b in bars if b.day <= exit_bar.day]
    base, held = bars[0], bars[1:]
    in_horizon = [b for b in held if b.day <= stored.target_day]
    if forecast.entry == "next_open":
        if not held or held[0].day != next_day:
            return NotScored(f"no bar for the entry day {next_day}")
        if _locked(base, held[0], up=True):
            return NotScored("locked at the upper limit at entry, so nobody could buy", final=True)
    if not history.adjusted:
        problem = _split_suspicion(forecast.reference_price, bars)
        if problem is not None:
            return problem
    if forecast.entry == "next_open":
        entry, basis = held[0].open, EntryBasis.NEXT_OPEN
    else:
        entry, basis = _entry(forecast.reference_price, base, history.adjusted, made_in_session)
    actual = _change(entry, exit_bar.close)
    low = min(0.0, _change(entry, min(b.low for b in held)))
    high = max(0.0, _change(entry, max(b.high for b in held)))
    cost = forecast.cost_bps / 10_000

    net: float | None
    adverse: float | None
    favourable: float | None
    match forecast.direction:
        case Direction.BULLISH:
            net, hit, adverse, favourable = actual - cost, actual > 0, low, high
        case Direction.BEARISH:
            net, hit, adverse, favourable = -actual - cost, actual < 0, 0.0 - high, 0.0 - low
        case Direction.NEUTRAL:
            net, adverse, favourable = None, None, None
            hit = abs(actual) <= forecast.neutral_band
    return Measurement(
        entry_price=entry,
        exit_price=exit_bar.close,
        exit_day=exit_bar.day,
        entry_basis=basis,
        reference_gap=_change(base.close, forecast.reference_price),
        actual_return=actual,
        net_return=net,
        hit=hit,
        event_happened=actual > forecast.threshold_return,
        max_adverse=adverse,
        max_favourable=favourable,
        target_touched=None
        if forecast.target is None
        else any(_change(entry, b.high) >= forecast.target.move for b in in_horizon),
        loss_touched=None
        if forecast.loss is None
        else any(_change(entry, b.low) <= -forecast.loss.move for b in in_horizon),
        missing_days=max(0, sessions - len(in_horizon)),
        history_source=history.source,
        history_adjusted=history.adjusted,
        is_sample=history.is_sample,
    )


def _exit(
    bars: list[DailyBar], target_day: date, must_be_sellable: bool, may_be_late: bool
) -> DailyBar | NotScored:
    on_day = next((b for b in bars if b.day == target_day), None)
    if not must_be_sellable:
        return on_day or NotScored(f"no bar for the target day {target_day}")
    if on_day is None and not may_be_late:
        return NotScored(f"no bar for the target day {target_day}")
    for before, bar in pairwise(bars):
        if bar.day >= target_day and not _locked(before, bar, up=False):
            return bar
    return NotScored(f"could not be sold on or after {target_day}")


def _locked(before: DailyBar, bar: DailyBar, *, up: bool) -> bool:
    if bar.high != bar.low:
        return False
    move = bar.close / before.close - 1
    return move >= _LOCK_MOVE if up else move <= -_LOCK_MOVE


def _entry(
    reference: Decimal, base: DailyBar, adjusted: bool, made_in_session: bool
) -> tuple[Decimal, EntryBasis]:
    if not made_in_session:
        return base.close, EntryBasis.BASE_CLOSE
    if not base.low <= reference <= base.high:
        return base.close, EntryBasis.BASE_CLOSE_FALLBACK
    if adjusted:
        return reference, EntryBasis.REFERENCE_PRICE_ASSUMED
    return reference, EntryBasis.REFERENCE_PRICE


def _split_suspicion(reference: Decimal, bars: list[DailyBar]) -> NotScored | None:
    if abs(reference / bars[0].close - 1) > MAX_UNADJUSTED_GAP:
        return NotScored(
            "the reference price is far from the base close on unadjusted history", final=True
        )
    for before, after in pairwise(bars):
        if abs(after.open / before.close - 1) > MAX_UNADJUSTED_GAP:
            return NotScored(
                f"large gap on {after.day} on unadjusted history, possibly a split", final=True
            )
    return None


def _is_sane(bar: DailyBar) -> bool:
    prices = (bar.open, bar.high, bar.low, bar.close)
    return (
        all(p.is_finite() and p > 0 for p in prices)
        and bar.low <= min(bar.open, bar.close)
        and bar.high >= max(bar.open, bar.close)
    )


def _change(start: Decimal, end: Decimal) -> float:
    return float(end / start - 1)


def _improves(current: Outcome, result: Measurement | NotScored) -> bool:
    if isinstance(result, NotScored):
        return False
    return current.measurement is None or _differs(current.measurement, result)


def _differs(old: Measurement, new: Measurement) -> bool:
    """Compare results, not prices: a later dividend rescales prices but not returns."""
    exact = (
        "hit",
        "event_happened",
        "entry_basis",
        "missing_days",
        "exit_day",
        "target_touched",
        "loss_touched",
    )
    if any(getattr(old, name) != getattr(new, name) for name in exact):
        return True
    for name in ("actual_return", "net_return", "max_adverse", "max_favourable"):
        a, b = getattr(old, name), getattr(new, name)
        if a is not None and b is not None and not math.isclose(a, b, abs_tol=1e-9):
            return True
    return False
