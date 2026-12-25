"""The alert engine: takes quotes, events, account figures and forecasts.
One alert for each occurrence.

How "once" holds, also across restarts and two engines on one storage:

* A rule is armed until it fires. It is armed again only after the condition has clearly ended.
* The firing, the rule's new state, the notification and the audit entry commit together.
* Each occurrence has a number, and the database refuses a second firing with the same number.

A quote that fires nothing makes no database write, apart from a rule being armed again or a bar
closing. No network or AI call happens here: sending is the dispatcher's work.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, NamedTuple

from ..calendar import CalendarError, Session, TradingCalendar
from ..chain import canonical_json
from ..clock import IST, Clock, require_aware
from ..db import STORAGE_ERRORS
from ..notify.inapp import IN_APP
from ..notify.outbox import Outbox
from ..ops.audit import AuditLog
from ..ops.metrics import Metrics
from ..types import AccountDay, ForecastUpdate, MarketEvent, Quote
from .bars import Bar, BarBuilder
from .checks import (
    BarCheck,
    Check,
    DayMoveCheck,
    DayVolumeCheck,
    IndicatorCheck,
    PriceLevelCheck,
    StaleCheck,
    Verdict,
    VolumeCheck,
    WindowMoveCheck,
    rupees,
)
from .gate import GateResult, QuoteGate
from .message import fill_in
from .rules import (
    AlertSpec,
    DailyLoss,
    EventMatch,
    ForecastChange,
    IndicatorCondition,
    Interval,
    PercentMove,
    PriceLevel,
    StaleFeed,
    VolumeJump,
)
from .store import AlertStore, Firing, RuleState, StoredRule

logger = logging.getLogger(__name__)

ACTOR = "alert-engine"
_BAR_GRACE = timedelta(seconds=2)
"""How long after a bar's end to wait for its last quotes."""
DAY_ONLY_AGE = timedelta(days=5)
"""How long an event without a time of day counts as new. A filing of the evening before a long
weekend is loaded after it."""


@dataclass(frozen=True, slots=True)
class QuoteResult:
    gate: GateResult
    firings: tuple[Firing, ...] = ()


@dataclass(slots=True, eq=False)
class _Runtime:
    """One rule on one kind of data. Sample and real data never share state."""

    rule: StoredRule
    is_sample: bool
    state: RuleState
    judged: bool
    """False until the condition has been known once."""
    check: Check

    @property
    def spec(self) -> AlertSpec:
        return self.rule.spec


@dataclass(slots=True, eq=False)
class _Series:
    """The bars of one interval, and the checks that use them."""

    interval: Interval
    builder: BarBuilder
    listeners: list[tuple[_Runtime, BarCheck]] = field(default_factory=list)
    last_start: datetime | None = None


@dataclass(slots=True, eq=False)
class _Book:
    """Everything the engine holds for one instrument and one kind of data."""

    runtimes: list[_Runtime] = field(default_factory=list)
    series: dict[Interval, _Series] = field(default_factory=dict)


@dataclass(slots=True, eq=False)
class _EventRule:
    """A rule that no price drives: news, the account or a forecast."""

    rule: StoredRule
    keywords: re.Pattern[str] | None
    states: dict[bool, RuleState]
    lost_on: dict[bool, date] = field(default_factory=dict)
    """The last session whose loss was reported, so that it isn't tried again at every look."""


class _Due(NamedTuple):
    """A rule that should fire, with what was seen at that moment."""

    runtime: _Runtime
    market_at: datetime
    source: str
    phrase: str
    figures: dict[str, Any]
    note: str | None = None
    """The text of the message, in place of the time and source of a live price."""


def _due(runtime: _Runtime, market_at: datetime, source: str) -> _Due:
    return _Due(runtime, market_at, source, *runtime.check.describe())


_BookKey = tuple[str, bool]


class AlertEngine:
    """``store``, ``outbox`` and ``audit`` must share one ``Storage``. Calls are serialised."""

    def __init__(
        self,
        store: AlertStore,
        outbox: Outbox,
        audit: AuditLog,
        calendar: TradingCalendar,
        clock: Clock,
        metrics: Metrics,
        *,
        gate: QuoteGate | None = None,
        max_event_age: timedelta = timedelta(hours=6),
        on_fired: Callable[[], None] | None = None,
        standby: bool = False,
    ) -> None:
        """On ``standby`` it holds no rules and writes nothing until ``start_over``."""
        self._store = store
        self._outbox = outbox
        self._audit = audit
        self._calendar = calendar
        self._clock = clock
        self._metrics = metrics
        self.gate = gate or QuoteGate(calendar)
        self._max_event_age = max_event_age
        self._on_fired = on_fired
        self._lock = threading.RLock()
        self._rules: dict[str, StoredRule] = {}
        self._by_instrument: dict[str, list[StoredRule]] = {}
        self._books: dict[_BookKey, _Book] = {}
        self._event_rules: list[_EventRule] = []
        self._data_version = -1
        self._started = clock.now()
        self._unsaved: dict[_Runtime, _Due] = {}
        """Bar alerts that the database refused. No later quote would raise them again.
        shortcut: held in memory, so a restart during a database outage loses them."""
        self._ended: set[_Runtime] = set()
        """Those of them whose condition has ended since."""
        self.storage_ok = True
        if not standby:
            self.refresh()

    def start_over(self) -> None:
        """Forget what is in memory and read it all again, when this engine takes over from one in
        another process. What that one saw since is only in the storage."""
        with self._lock:
            self.stand_by()
            self._started = self._clock.now()
            self.refresh()

    def stand_by(self) -> None:
        """Hold no rules. A failure to save that came from losing the turn is over with it."""
        with self._lock:
            self.gate = QuoteGate(self._calendar)
            self._rules, self._books, self._by_instrument, self._event_rules = {}, {}, {}, []
            self._unsaved, self._ended = {}, set()
            self._data_version = -1
            self._metrics.active_rules.set(0)
            self.storage_ok = True

    # --- input

    def on_quote(self, quote: Quote) -> QuoteResult:
        """Process one quote. Doubtful quotes are counted and ignored."""
        started = time.perf_counter()
        with self._lock:
            result, session = self.gate.check(quote, self._clock.now())
            self._metrics.quotes.labels(result).inc()
            if session is None:
                return QuoteResult(result)
            book = self._book(quote.instrument_id, quote.is_sample)
            due = self._evaluate(book, quote, session) if book is not None else []
            found = [_due(r, quote.exchange_ts, quote.source) for r in due]
            firings = self._fire(found) if found else ()
        self._metrics.quote_seconds.observe(time.perf_counter() - started)
        if firings and self._on_fired:
            self._on_fired()
        return QuoteResult(result, firings)

    def on_day_close(self, quote: Quote, volumes: Sequence[int], note: str = "") -> QuoteResult:
        """Process a finished day's prices, for an app without live ones. ``DayCheck`` calls it.

        ``quote`` has the time of the session's close. ``volumes`` are those of the sessions before
        it, oldest first, and ``note`` is added to the message. A day that was already judged fires
        nothing. No later quote would raise an alert that is lost here, so a database error is
        raised and nothing is saved. Then make a new engine and send the day again.
        """
        with self._lock:
            result, session = self.gate.check(quote, self._clock.now())
            self._metrics.quotes.labels(result).inc()
            book = None if session is None else self._book(quote.instrument_id, quote.is_sample)
            if session is None or book is None:
                return QuoteResult(result)
            day = f"{session.day:%d %b %Y}"
            text = f"Checked once, on the close of {day}. Source: {quote.source}."
            if note:
                text += f"\n{note}"
            with self._store.db.transaction(durable=True):
                self.storage_ok = True
                for runtime in book.runtimes:
                    if isinstance(runtime.check, DayVolumeCheck):
                        runtime.check.past = volumes
                due = self._evaluate(book, quote, session, known_from=session.close)
                # Before firing, which would clear the mark of a state that could not be saved.
                if not self.storage_ok:
                    raise sqlite3.OperationalError(f"The alerts of {day} could not be saved.")
                found = [_due(r, quote.exchange_ts, quote.source) for r in due]
                firings = self._fire(
                    [d._replace(phrase=f"{d.phrase} (close of {day})", note=text) for d in found]
                )
                if not self.storage_ok:
                    raise sqlite3.OperationalError(f"The alerts of {day} could not be saved.")
        return QuoteResult(result, firings)

    def on_event(self, event: MarketEvent) -> tuple[Firing, ...]:
        """Process one event. A database error is raised, so that the caller can send it again;
        repeating an event is harmless."""
        now = self._clock.now()
        occurred, received = require_aware(event.occurred_at), require_aware(event.received_at)
        max_age = DAY_ONLY_AGE if event.day_only else self._max_event_age
        if now - occurred > max_age or occurred > now + timedelta(minutes=5):
            self._metrics.events.labels("wrong_age").inc()
            return ()
        with self._lock:
            matches = [r for r in self._event_rules if self._wants(r, event, received, now)]
            firings = self._fire_event(matches, event, now) if matches else ()
        self._metrics.events.labels("fired" if firings else "accepted").inc()
        if firings and self._on_fired:
            self._on_fired()
        return firings

    def on_account(self, account: AccountDay) -> tuple[Firing, ...]:
        """Call after each change in the account's value. Fires at most once a session, whose loss
        counts until the next one opens: with daily prices it is known only after the close.

        Broken figures and database errors are raised: a loss warning must not vanish quietly.
        """
        require_aware(account.as_of)
        loss, limit = account.loss, account.max_daily_loss
        if not (loss.is_finite() and limit.is_finite() and limit > 0):
            raise ValueError("account figures must be finite, and the loss limit above zero")
        now = self._clock.now()
        if not self._is_newest(account.session, now):
            return ()
        with self._lock:
            matches = [r for r in self._event_rules if self._lost(r, account)]
            firings = self._fire_account(matches, account, now) if matches else ()
        if firings and self._on_fired:
            self._on_fired()
        return firings

    def on_forecast(self, update: ForecastUpdate) -> tuple[Firing, ...]:
        """Process one new forecast. Fires at most once for each horizon and session. A database
        error is raised, so that the caller can send it again; a repeat is harmless."""
        require_aware(update.made_at)
        if not (0 <= update.probability <= 1 and 0 <= update.previous <= 1):
            raise ValueError("a forecast's chances must be from 0 to 1")
        now = self._clock.now()
        with self._lock:
            matches = [r for r in self._event_rules if self._changed(r, update, now)]
            firings = self._fire_forecast(matches, update, now) if matches else ()
        if firings and self._on_fired:
            self._on_fired()
        return firings

    def tick(self) -> tuple[Firing, ...]:
        """Call about once a second: closes finished bars, ends expired rules, sees new rules."""
        fired: list[Firing] = []
        with self._lock:
            now = self._clock.now()
            if self._store.db.version() != self._data_version:
                self.refresh()
            if not self.storage_ok:
                self._probe_storage()
            if self._unsaved:
                fired += self._fire(list(self._unsaved.values()))
            for book in list(self._books.values()):
                due: list[_Runtime] = []
                for series in book.series.values():
                    bar = series.builder.close_if_over(now, _BAR_GRACE)
                    if bar is not None:
                        due += self._on_bar(series, bar, now)
                if due:
                    fired += self._fire([_due(r, now, "bar close") for r in due])
            quiet = self._gone_quiet(now)
            if quiet:
                fired += self._fire([_due(r, now, "price feed check") for r in quiet])
            self._expire(now)
        if fired and self._on_fired:
            self._on_fired()
        return tuple(fired)

    def seed_bars(
        self,
        instrument_id: str,
        interval: Interval,
        bars: Sequence[Bar],
        *,
        is_sample: bool = False,
    ) -> None:
        """Load past closed bars, so that an indicator needn't wait to collect its own.

        Prices must be adjusted for corporate actions up to today. What is saved up to the last
        of these bars is replaced, so pass all the history that is wanted.
        """
        with self._lock:
            self._store.replace_bars(instrument_id, interval, is_sample, bars)
            self._books.pop((instrument_id, is_sample), None)
            self._book(instrument_id, False)

    # --- rules

    def refresh(self) -> None:
        """Read the active rules again. Rules that didn't change keep their state.

        All or nothing: after a read error the engine still holds what it had, and the next call
        tries again.
        """
        with self._lock:
            version = self._store.db.version()
            current = self._store.active_revisions()
            known = {rule_id: rule.revision for rule_id, rule in self._rules.items()}
            if current != known:
                changed = {
                    i for i in known.keys() | current.keys() if known.get(i) != current.get(i)
                }
                rules = dict(self._rules)
                touched: set[str] = set()
                for rule_id in changed:
                    before = rules.pop(rule_id, None)
                    if rule_id in current:
                        rules[rule_id] = self._store.require(rule_id)
                    for rule in (before, rules.get(rule_id)):
                        if rule is not None and rule.spec.instrument_id is not None:
                            touched.add(rule.spec.instrument_id)
                self._rebuild(rules, touched, changed)
            self._data_version = version

    def _rebuild(self, rules: dict[str, StoredRule], touched: set[str], changed: set[str]) -> None:
        grouped: defaultdict[str, list[StoredRule]] = defaultdict(list)
        events: list[StoredRule] = []
        for rule in rules.values():
            if isinstance(rule.spec.trigger, EventMatch | DailyLoss | ForecastChange):
                events.append(rule)
            elif rule.spec.instrument_id is not None:
                grouped[rule.spec.instrument_id].append(rule)
        kept = {e.rule.rule_id: e for e in self._event_rules if e.rule.rule_id not in changed}
        event_rules = [kept.get(r.rule_id) or self._event_rule(r) for r in events]
        books = dict(self._books)
        for instrument_id in touched:
            for is_sample in (False, True):
                old = books.pop((instrument_id, is_sample), None)
                # The book for real data is built now, so that the first quote doesn't pay for it.
                if instrument_id in grouped and (old is not None or not is_sample):
                    books[instrument_id, is_sample] = self._build(
                        grouped[instrument_id], is_sample, old, changed
                    )
        self._rules, self._books, self._event_rules = rules, books, event_rules
        self._by_instrument = dict(grouped)
        self._metrics.active_rules.set(len(rules))

    def _event_rule(self, rule: StoredRule) -> _EventRule:
        trigger = rule.spec.trigger
        words = trigger.keywords if isinstance(trigger, EventMatch) else ()
        pattern = None
        if words:
            choices = "|".join(re.escape(w) for w in words)
            pattern = re.compile(rf"(?<!\w)(?:{choices})(?!\w)", re.IGNORECASE)
        states = {
            s: self._store.state(rule.rule_id, rule.revision, s) or RuleState()
            for s in (False, True)
        }
        return _EventRule(rule, pattern, states)

    def _book(self, instrument_id: str, is_sample: bool) -> _Book | None:
        """The book for an instrument, built on first use. None when no rule needs one."""
        key = (instrument_id, is_sample)
        found = self._books.get(key)
        rules = self._by_instrument.get(instrument_id)
        if found is None and rules:
            found = self._books[key] = self._build(rules, is_sample)
        return found

    def _build(
        self,
        rules: Sequence[StoredRule],
        is_sample: bool,
        old: _Book | None = None,
        changed: Iterable[str] = (),
    ) -> _Book:
        """With ``old``, what is unchanged moves over: adding a rule doesn't reset the others."""
        book = _Book()
        keep = {r.rule.rule_id: r for r in old.runtimes} if old else {}
        for rule_id in changed:
            keep.pop(rule_id, None)
        for rule in rules:
            runtime = keep.get(rule.rule_id)
            if runtime is None:
                runtime = self._runtime(rule, is_sample, book, old)
                if runtime is None:
                    continue
            elif isinstance(rule.spec.trigger, VolumeJump | IndicatorCondition):
                self._listen(runtime, runtime.check, rule.spec.trigger.interval, book, old)
            book.runtimes.append(runtime)
        return book

    def _runtime(
        self, rule: StoredRule, is_sample: bool, book: _Book, old: _Book | None
    ) -> _Runtime | None:
        saved = self._store.state(rule.rule_id, rule.revision, is_sample)
        state = saved or RuleState()
        if rule.spec.repeat == "once" and state.episode:
            return None  # Fired on sample data: over there, still open for real data.
        trigger = rule.spec.trigger
        check: Check
        match trigger:
            case PriceLevel():
                check = PriceLevelCheck(trigger)
            case PercentMove():
                check = (
                    DayMoveCheck(trigger)
                    if trigger.window_seconds is None
                    else WindowMoveCheck(trigger)
                )
            case VolumeJump(interval=Interval.D1):
                check = DayVolumeCheck(trigger)
            case VolumeJump():
                series = self._series(trigger.interval, book, old)
                check = VolumeCheck(trigger, series.builder)
            case IndicatorCondition():
                check = IndicatorCheck(trigger)
            case StaleFeed():
                check = StaleCheck(trigger)
            case EventMatch() | DailyLoss() | ForecastChange():
                return None
        # An outage is counted from when the rule was made, so it is never "already true" then.
        judged = saved is not None or isinstance(check, StaleCheck)
        runtime = _Runtime(rule, is_sample, state, judged, check)
        if isinstance(trigger, VolumeJump | IndicatorCondition):
            self._listen(runtime, check, trigger.interval, book, old)
            self._replay(runtime, trigger.interval, book)
        return runtime

    def _series(self, interval: Interval, book: _Book, old: _Book | None) -> _Series:
        series = book.series.get(interval)
        if series is None:
            before = old.series.get(interval) if old else None
            series = _Series(interval, before.builder if before else BarBuilder(interval))
            series.last_start = before.last_start if before else None
            book.series[interval] = series
        return series

    def _listen(
        self, runtime: _Runtime, check: Check, interval: Interval, book: _Book, old: _Book | None
    ) -> None:
        if isinstance(check, VolumeCheck | IndicatorCheck):
            self._series(interval, book, old).listeners.append((runtime, check))

    def _replay(self, runtime: _Runtime, interval: Interval, book: _Book) -> None:
        """Feed saved bars to a new check. What they show is past, so nothing fires."""
        check, trigger = runtime.check, runtime.spec.trigger
        if isinstance(check, IndicatorCheck):
            count = check.warmup
        elif isinstance(check, VolumeCheck) and isinstance(trigger, VolumeJump):
            count = trigger.lookback_bars
        else:
            return
        series = book.series[interval]
        previous: datetime | None = None
        verdict = Verdict.UNKNOWN
        instrument_id = runtime.spec.instrument_id or ""
        for bar in self._store.bars(instrument_id, interval, runtime.is_sample, count):
            missing = self._missing(interval, previous, bar.start)
            verdict = check.on_bar(bar, missing, self._calendar.local_date(bar.start))
            previous = bar.start
        if verdict not in (Verdict.UNKNOWN, Verdict.NEAR) and not runtime.judged:
            runtime.judged = True
            if runtime.spec.waits:
                self._save_state(runtime, RuleState(armed=verdict is not Verdict.ACTIVE))
        if previous is not None and (series.last_start is None or previous > series.last_start):
            series.last_start = previous

    # --- evaluation

    def _evaluate(
        self, book: _Book, quote: Quote, session: Session, *, known_from: datetime | None = None
    ) -> list[_Runtime]:
        """``known_from`` is when people could first see the session's prices. None: its open."""
        due: list[_Runtime] = []
        for series in book.series.values():
            bar = series.builder.add(quote, session)
            if bar is not None:
                due += self._on_bar(series, bar, quote.exchange_ts)
        for runtime in book.runtimes:
            verdict = runtime.check.on_quote(quote, session)
            seen = runtime.state.changed_at or runtime.state.last_fired_at
            # Delivered again after a restart: this moment was already judged. A stale feed alert is
            # judged by our clock instead, and any price that passes the gate ends the outage.
            if (
                seen is not None
                and quote.exchange_ts <= seen
                and not isinstance(runtime.check, StaleCheck)
            ):
                continue
            if verdict is not Verdict.UNKNOWN and self._is_due(
                runtime,
                verdict,
                quote.exchange_ts,
                session.day,
                new=not runtime.judged
                and self._new_today(runtime, quote, known_from or session.open),
            ):
                due.append(runtime)
        return due

    def _gone_quiet(self, now: datetime) -> list[_Runtime]:
        """The stale feed rules that are due. Only an open market can be quiet."""
        try:
            session = self._calendar.session(self._calendar.local_date(now))
        except CalendarError:
            return []
        if session is None or not session.contains(now):
            return []
        due = []
        for (instrument_id, is_sample), book in self._books.items():
            sample_at = self.gate.last_accepted(instrument_id, is_sample=True)
            at = sample_at if is_sample else self.gate.last_accepted(instrument_id)
            # An app running on sample prices has no real feed to lose.
            if at is None and (is_sample or sample_at is not None):
                continue
            for runtime in book.runtimes:
                check = runtime.check
                if not isinstance(check, StaleCheck):
                    continue
                last_price = at or session.open
                since = max(session.open, self._started, runtime.rule.updated_at, last_price)
                if now - since > check.limit and self._is_due(
                    runtime, Verdict.ACTIVE, now, session.day
                ):
                    due.append(runtime)
        return due

    def _on_bar(self, series: _Series, bar: Bar, now: datetime) -> list[_Runtime]:
        if not series.listeners or (
            series.last_start is not None and bar.start <= series.last_start
        ):
            return []
        missing = self._missing(series.interval, series.last_start, bar.start)
        series.last_start = bar.start
        day = self._calendar.local_date(bar.start)
        first = series.listeners[0][0]
        try:
            self._store.save_bars(
                first.spec.instrument_id or "", series.interval, first.is_sample, [bar]
            )
        except STORAGE_ERRORS:
            self._storage_failed("bar")  # Only a restart would miss it.
        due = []
        for runtime, check in series.listeners:
            verdict = check.on_bar(bar, missing, day)
            # Where the way back is an occurrence too, the next bar tells it, see ``_has_crossed``.
            if verdict is Verdict.CLEAR and runtime in self._unsaved and not runtime.check.flips:
                self._ended.add(runtime)
            if verdict is not Verdict.UNKNOWN and self._is_due(runtime, verdict, now, day):
                due.append(runtime)
        return due

    @staticmethod
    def _new_today(runtime: _Runtime, quote: Quote, known_from: datetime) -> bool:
        """Whether what this first look shows began after the rule was made. Only a rule made
        before today's prices were known can tell: a day's move and volume are new each day, and a
        price level is new when the previous close hadn't reached it. Without that close, nobody
        can say."""
        if runtime.rule.updated_at >= known_from:
            return False
        check = runtime.check
        if isinstance(check, PriceLevelCheck):
            before = quote.prev_close
            return before is not None and check.holds(before) != check.holds(quote.price)
        return check.daily

    def _is_due(
        self,
        runtime: _Runtime,
        verdict: Verdict,
        at: datetime,
        day: date,
        *,
        new: bool = False,
    ) -> bool:
        """Move the rule's state on, and say whether it should fire. ``at`` is the time of this
        judgement, which the cooldown counts from."""
        if runtime.check.flips:
            return self._has_crossed(runtime, verdict, at, new=new)
        state = runtime.state
        if not runtime.judged:
            runtime.judged = True
            if runtime.spec.waits and not (new and verdict is Verdict.ACTIVE):
                armed = verdict is not Verdict.ACTIVE
                self._save_state(runtime, RuleState(armed=armed, changed_at=at))
                return False
        if state.armed:
            return verdict is Verdict.ACTIVE and not self._cooling(runtime.spec, state, at)
        if runtime.spec.repeat == "once" and state.episode:
            return False
        fired = state.last_fired_at
        # With no firing, the rule was already true when made. For a day's condition, that was then.
        since = fired or runtime.rule.updated_at
        new_day = runtime.check.daily and self._calendar.local_date(since) != day
        if verdict is Verdict.CLEAR or new_day:
            self._save_state(runtime, RuleState(True, state.episode, fired, at))
            return verdict is Verdict.ACTIVE and not self._cooling(runtime.spec, state, at)
        return False

    def _has_crossed(self, runtime: _Runtime, verdict: Verdict, at: datetime, *, new: bool) -> bool:
        """``_is_due`` for a check that fires both ways. There ``armed`` says that the last known
        side is the lower one, so a restart or a failed save forgets no crossing."""
        if verdict is Verdict.NEAR:
            return False
        below = verdict is Verdict.CLEAR
        if not runtime.judged:
            runtime.judged = True
            self._save_state(runtime, RuleState(armed=below != new, changed_at=at))
        state = runtime.state
        if state.armed == below or (runtime.spec.repeat == "once" and state.episode):
            return False
        return not self._cooling(runtime.spec, state, at)

    @staticmethod
    def _cooling(spec: AlertSpec, state: RuleState, at: datetime) -> bool:
        return state.last_fired_at is not None and at - state.last_fired_at < timedelta(
            seconds=spec.cooldown_seconds
        )

    def _save_state(self, runtime: _Runtime, state: RuleState) -> None:
        runtime.state = state
        try:
            with self._store.db.transaction():
                self._store.save_state(
                    runtime.rule.rule_id, runtime.rule.revision, runtime.is_sample, state
                )
        except STORAGE_ERRORS:
            self._storage_failed("state")

    def _missing(self, interval: Interval, before: datetime | None, start: datetime) -> int:
        """Bars lost between two bar starts, counted over sessions."""
        if before is None:
            return 0
        try:
            day_a, day_b = self._calendar.local_date(before), self._calendar.local_date(start)
            sessions = self._calendar.sessions_between(day_a, day_b)
            seconds = interval.seconds
            if seconds is None:
                return sessions - 1
            length = timedelta(seconds=seconds)
            if day_a == day_b:
                return (start - before) // length - 1
            a, b = self._calendar.session(day_a), self._calendar.session(day_b)
        except CalendarError:
            return IndicatorCheck.MAX_MISSING_BARS + 1
        if a is None or b is None:
            return IndicatorCheck.MAX_MISSING_BARS + 1
        rest_of_day = -((before - a.close) // length) - 1
        whole_days = (sessions - 1) * -((b.open - b.close) // length)
        return rest_of_day + whole_days + (start - b.open) // length

    # --- firing

    def _fire(self, due: Sequence[_Due]) -> tuple[Firing, ...]:
        now = self._clock.now()
        saved: list[tuple[_Runtime, Firing | None, RuleState]] = []
        try:
            with self._store.db.transaction(durable=True):
                for item in due:
                    outcome = self._fire_one(item, now)
                    if outcome is not None:
                        saved.append((item.runtime, *outcome))
        except STORAGE_ERRORS:
            # Nothing was saved and the rules stay armed, so the next quote tries again. An
            # indicator is judged once a bar, so its alert is kept for ``tick``.
            for item in due:
                if isinstance(item.runtime.check, IndicatorCheck):
                    self._unsaved.setdefault(item.runtime, item)
            self._storage_failed("firing")
            return ()
        self.storage_ok = True
        firings = []
        for runtime, firing, state in saved:
            runtime.state = state
            if firing is not None:
                firings.append(firing)
                self._metrics.firings.labels(runtime.spec.trigger.kind).inc()
        for item in due:
            self._unsaved.pop(item.runtime, None)
            if item.runtime in self._ended:
                # The condition ended while the alert waited to be saved.
                self._ended.discard(item.runtime)
                self._save_state(item.runtime, replace(item.runtime.state, armed=True))
        return tuple(firings)

    def _fire_one(self, item: _Due, now: datetime) -> tuple[Firing | None, RuleState] | None:
        """Save one firing. None when the rule was changed or ended since it was loaded."""
        runtime, market_at, source, phrase, figures, note = item
        rule, sample = runtime.rule, runtime.is_sample
        if not self._store.is_current(rule.rule_id, rule.revision) or self._expired(rule, now):
            return None
        saved = self._store.state(rule.rule_id, rule.revision, sample)
        if saved is not None and saved.episode > runtime.state.episode:
            return None, saved  # Another engine on this storage was first.
        # After a crossing the rule waits for the way back, see ``_has_crossed``.
        armed = runtime.check.flips and not runtime.state.armed
        state = RuleState(armed, runtime.state.episode + 1, market_at, market_at)
        symbol = (rule.spec.instrument_id or "").partition(":")[2]
        firing = self._save(
            rule,
            title=f"{symbol} {phrase}",
            body=note
            or f"{'Checked' if isinstance(runtime.check, StaleCheck) else 'Price time'}: "
            f"{_ist(market_at)}. Source: {source}.",
            detail={**figures, "source": source, "trigger": rule.spec.trigger.kind},
            occurrence=str(state.episode),
            instrument_id=rule.spec.instrument_id,
            now=now,
            market_at=market_at,
            is_sample=sample,
            state=state,
        )
        return firing, state

    def _save(
        self,
        rule: StoredRule,
        *,
        title: str,
        body: str,
        detail: dict[str, Any],
        occurrence: str,
        instrument_id: str | None,
        now: datetime,
        market_at: datetime,
        is_sample: bool,
        state: RuleState,
    ) -> Firing | None:
        """Write everything that belongs to a firing. None when it is already there."""
        if rule.spec.message is not None:
            own = fill_in(
                rule.spec.message,
                name=rule.spec.name,
                instrument_id=instrument_id,
                figures=detail,
                market_at=market_at,
                now=now,
            )
            body = f"{own}\n{body}"
        firing = Firing(
            firing_id=uuid.uuid4().hex,
            rule_id=rule.rule_id,
            instrument_id=instrument_id,
            fired_at=now,
            market_at=market_at,
            is_sample=is_sample,
            title=title,
            body=f"{body}\nAlert: {rule.spec.name}",
            detail=canonical_json(detail),
        )
        kind = "sample" if is_sample else "real"
        key = json.dumps([rule.rule_id, rule.revision, kind, occurrence])
        if not self._store.add_firing(firing, key):
            return None
        channels, quiet = rule.spec.channels, rule.spec.quiet
        if quiet is not None and rule.spec.severity != "critical" and quiet.covers(now):
            channels = (IN_APP,)
        self._store.save_state(rule.rule_id, rule.revision, is_sample, state)
        self._outbox.enqueue(
            dedupe_key=f"alert:{key}",
            kind="alert",
            title=firing.title,
            body=firing.body,
            severity=rule.spec.severity,
            channels=channels,
            instrument_id=instrument_id,
            ref_id=firing.firing_id,
            is_sample=is_sample,
        )
        self._audit.record(
            ACTOR, "alert.fired", rule.rule_id, {"firing_id": firing.firing_id, "data": kind}
        )
        if rule.spec.repeat == "once" and not is_sample:
            self._store.finish(rule.rule_id, "fired")
        return firing

    # --- events

    def _wants(
        self, entry: _EventRule, event: MarketEvent, received: datetime, now: datetime
    ) -> bool:
        spec, trigger = entry.rule.spec, entry.rule.spec.trigger
        state = entry.states[event.is_sample]
        if (
            not isinstance(trigger, EventMatch)
            or received < entry.rule.created_at
            or (spec.instrument_id is not None and spec.instrument_id not in event.instruments)
            or not event.severity >= trigger.min_severity
            or (trigger.verified_only and not event.verified)
            or (trigger.kinds and event.kind not in trigger.kinds)
            or (trigger.tags and event.tags.isdisjoint(trigger.tags))
            or (entry.keywords is not None and not entry.keywords.search(event.headline))
        ):
            return False
        if spec.repeat == "once" and state.episode:
            return False
        return not self._cooling(spec, state, now)

    def _fire_event(
        self, matches: Sequence[_EventRule], event: MarketEvent, now: datetime
    ) -> tuple[Firing, ...]:
        saved: list[tuple[_EventRule, Firing, RuleState]] = []
        with self._store.db.transaction(durable=True):
            for entry in matches:
                rule = entry.rule
                if not self._store.is_current(rule.rule_id, rule.revision) or self._expired(
                    rule, now
                ):
                    continue
                state = RuleState(True, entry.states[event.is_sample].episode + 1, now)
                instrument_id = rule.spec.instrument_id or (
                    event.instruments[0] if len(event.instruments) == 1 else None
                )
                what = "Announcement" if event.kind == "announcement" else "News"
                when = _ist(event.occurred_at)
                if event.day_only:
                    when = when.partition(",")[0]
                why = event.reasons.get(instrument_id or "")
                firing = self._save(
                    rule,
                    title=f"{what}: {_storable(event.headline)}",
                    body=f"Reported by {_storable(event.source)}, {when}."
                    f" {'Confirmed' if event.verified else 'Not confirmed yet'}."
                    + (f"\nWhy: {_storable(why)}" if why else ""),
                    detail={
                        "trigger": "event",
                        "event_id": event.event_id,
                        "event_kind": event.kind,
                        "severity": event.severity,
                        "verified": event.verified,
                        "source": _storable(event.source),
                    },
                    occurrence=f"event:{event.event_id}",
                    instrument_id=instrument_id,
                    now=now,
                    market_at=event.occurred_at,
                    is_sample=event.is_sample,
                    state=state,
                )
                if firing is not None:
                    saved.append((entry, firing, state))
        for entry, _, state in saved:
            entry.states[event.is_sample] = state
            self._metrics.firings.labels("event").inc()
        return tuple(firing for _, firing, _ in saved)

    # --- the account

    def _is_newest(self, session: date, now: datetime) -> bool:
        """Whether no later session has opened yet."""
        today = self._calendar.local_date(now)
        if session >= today:
            return session == today
        try:
            following = self._calendar.session(self._calendar.add_sessions(session, 1))
        except CalendarError:
            return False
        return following is not None and now < following.open

    def _lost(self, entry: _EventRule, account: AccountDay) -> bool:
        spec, trigger = entry.rule.spec, entry.rule.spec.trigger
        if not isinstance(trigger, DailyLoss):
            return False
        state = entry.states[account.is_sample]
        if spec.repeat == "once" and state.episode:
            return False
        if entry.lost_on.get(account.is_sample) == account.session:
            return False
        return account.loss * 100 >= account.max_daily_loss * trigger.pct_of_limit

    def _fire_account(
        self, matches: Sequence[_EventRule], account: AccountDay, now: datetime
    ) -> tuple[Firing, ...]:
        saved: list[tuple[_EventRule, Firing, RuleState]] = []
        loss, limit = account.loss, account.max_daily_loss
        share = loss * 100 / limit
        is_today = account.session == self._calendar.local_date(now)
        whose = "Today's loss" if is_today else f"The loss of {account.session:%d %b}"
        with self._store.db.transaction(durable=True):
            for entry in matches:
                rule = entry.rule
                if not self._store.is_current(rule.rule_id, rule.revision) or self._expired(
                    rule, now
                ):
                    continue
                state = RuleState(True, entry.states[account.is_sample].episode + 1, now)
                firing = self._save(
                    rule,
                    title=f"{whose} is {rupees(loss)}, {share:.0f}% of the"
                    f" {rupees(limit)} daily limit",
                    body=f"Account figures from {_ist(account.as_of)}.",
                    detail={
                        "trigger": "daily_loss",
                        "loss": str(loss),
                        "max_daily_loss": str(limit),
                        "session": account.session.isoformat(),
                    },
                    occurrence=f"day:{account.session.isoformat()}",
                    instrument_id=None,
                    now=now,
                    market_at=account.as_of,
                    is_sample=account.is_sample,
                    state=state,
                )
                if firing is not None:
                    saved.append((entry, firing, state))
        for entry in matches:
            entry.lost_on[account.is_sample] = account.session
        for entry, _, state in saved:
            entry.states[account.is_sample] = state
            self._metrics.firings.labels("daily_loss").inc()
        return tuple(firing for _, firing, _ in saved)

    # --- forecasts

    def _changed(self, entry: _EventRule, update: ForecastUpdate, now: datetime) -> bool:
        spec, trigger = entry.rule.spec, entry.rule.spec.trigger
        if (
            not isinstance(trigger, ForecastChange)
            or spec.instrument_id != update.instrument_id
            # Another model is another opinion, not a change of one.
            or update.model_version != update.previous_model_version
        ):
            return False
        state = entry.states[update.is_sample]
        if spec.repeat == "once" and state.episode:
            return False
        # Through text, because 0.6 - 0.5 as floats is a little less than 0.1.
        moved = abs(Decimal(str(update.probability)) - Decimal(str(update.previous))) * 100
        changed = update.rises != update.previous_rises or moved >= trigger.points
        return changed and not self._cooling(spec, state, now)

    def _fire_forecast(
        self, matches: Sequence[_EventRule], update: ForecastUpdate, now: datetime
    ) -> tuple[Firing, ...]:
        symbol = update.instrument_id.partition(":")[2]
        what = "moved"
        if update.rises != update.previous_rises:
            what = "turned up" if update.rises else "turned down"
        model = _storable(update.model_version)
        direction = "rise" if update.rises else "fall"
        saved: list[tuple[_EventRule, Firing, RuleState]] = []
        with self._store.db.transaction(durable=True):
            for entry in matches:
                rule = entry.rule
                if not self._store.is_current(rule.rule_id, rule.revision) or self._expired(
                    rule, now
                ):
                    continue
                state = RuleState(True, entry.states[update.is_sample].episode + 1, now)
                firing = self._save(
                    rule,
                    title=f"{symbol} forecast {what}: chance of a gain"
                    f" {update.previous:.1%} before, {update.probability:.1%} now",
                    body=f"Over {update.horizon_sessions} sessions from"
                    f" {update.session:%d %b %Y}, by model {model}. It now expects a"
                    f" {direction}. A model's estimate, which can be wrong.",
                    detail={
                        "trigger": "forecast_change",
                        "probability": update.probability,
                        "previous": update.previous,
                        "horizon_sessions": update.horizon_sessions,
                        "session": update.session.isoformat(),
                        "model_version": model,
                    },
                    occurrence=f"forecast:{update.horizon_sessions}:{update.session.isoformat()}",
                    instrument_id=update.instrument_id,
                    now=now,
                    market_at=update.made_at,
                    is_sample=update.is_sample,
                    state=state,
                )
                if firing is not None:
                    saved.append((entry, firing, state))
        for entry, _, state in saved:
            entry.states[update.is_sample] = state
            self._metrics.firings.labels("forecast_change").inc()
        return tuple(firing for _, firing, _ in saved)

    # --- upkeep

    @staticmethod
    def _expired(rule: StoredRule, now: datetime) -> bool:
        return rule.spec.expires_at is not None and now >= rule.spec.expires_at

    def _expire(self, now: datetime) -> None:
        over = [r for r in self._rules.values() if self._expired(r, now)]
        if not over:
            return
        try:
            with self._store.db.transaction(durable=True):
                for rule in over:
                    if self._store.is_current(rule.rule_id, rule.revision):
                        self._store.finish(rule.rule_id, "expired")
        except STORAGE_ERRORS:
            self._storage_failed("expiry")
            return
        self.refresh()

    def _probe_storage(self) -> None:
        """One harmless write, so that health recovers without waiting for the next alert."""
        try:
            self._store.db.probe()
        except STORAGE_ERRORS:
            return
        self.storage_ok = True

    def _storage_failed(self, what: str) -> None:
        self.storage_ok = False
        self._metrics.storage_errors.inc()
        logger.exception("alert_storage_error", extra={"write": what})

    # --- for health checks

    def watched_instruments(self) -> tuple[str, ...]:
        """Instruments whose rules need prices."""
        return tuple(self._by_instrument)


def _ist(at: datetime) -> str:
    return at.astimezone(IST).strftime("%d %b %Y, %H:%M:%S IST")


def _storable(text: str) -> str:
    """Outside text can hold broken Unicode, which a database refuses."""
    return text.encode("utf-8", "replace").decode().replace("\0", "")
