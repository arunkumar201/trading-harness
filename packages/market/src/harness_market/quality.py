"""Decides what each tick is worth before anything else sees it.

Daily bars are checked by ``harness.quality.check_bars``; this module covers live data.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from statistics import median

from harness_market.ids import InstrumentId
from harness_market.reference import InstrumentMaster
from harness_market.session import IST, CalendarGap, MarketCalendar, Phase, Session
from harness_market.types import Flag, Tick, TimeBar

MAX_PRICE = Decimal(10**9)
MAX_QUANTITY = 10**12


class Rejected(StrEnum):
    BAD_PRICE = "bad_price"
    BAD_QUANTITY = "bad_quantity"
    FUTURE = "future"
    DUPLICATE = "duplicate"
    OUTSIDE_SESSION = "outside_session"
    NO_CALENDAR = "no_calendar"
    OLD_DAY = "old_day"
    MIXED = "mixed_sample_and_real"  # ``MarketFeed`` refuses it: the gate doesn't know the source


@dataclass(frozen=True, slots=True)
class Accepted:
    session: Session
    phase: Phase
    flags: frozenset[Flag]


class _Recent:
    """The last ``size`` tick keys of one instrument."""

    def __init__(self, size: int) -> None:
        self._order: deque[object] = deque(maxlen=size)
        self._seen: set[object] = set()

    def add(self, key: object) -> bool:
        """False if ``key`` was already there."""
        if key in self._seen:
            return False
        if len(self._order) == self._order.maxlen:
            self._seen.discard(self._order[0])
        self._order.append(key)
        self._seen.add(key)
        return True


# Limits for ``QualityRules``. On the undamaged sample day of ``harness.sample`` none of them fires
# (``tests/test_quality_day.py``). They are starting points: tune them on real market days.
MAX_STALE = timedelta(seconds=60)  # even a thin stock is worth a warning after a minute
GAP_MULTIPLE = 3  # stale after three times the usual gap between prices
JUMP_MOVES = 10  # a jump is ten times the usual move
MIN_JUMP_PCT = 1.0  # and at least 1%, so a flat stock's first real move is not flagged
FUTURE_SKEW = timedelta(seconds=2)
_ENOUGH = 10  # samples needed before a stock's own habits are used; see also ``stale_limit``


@dataclass(slots=True)
class _Habits:
    day: date
    newest: datetime
    reference: float
    """The last price taken as true."""
    pending: float | None
    """A jumped price that no second tick has confirmed yet."""
    gaps: deque[float]
    moves: deque[float]


class QualityRules:
    """What makes one stock's price odd, judged against that stock's own day."""

    def __init__(self, history: int = 50) -> None:
        self._history = history
        self._habits: dict[InstrumentId, _Habits] = {}

    def observe(
        self,
        tick: Tick,
        *,
        continuous: bool = True,
        band_pct: Decimal | None = None,
        prev_close: Decimal | None = None,
    ) -> frozenset[str]:
        """Why an accepted tick is suspect: empty when it is not. Call once per tick.

        Only continuous trading teaches a stock's habits: pre-open prices swing by design.
        """
        reasons = set()
        if tick.exchange_ts - tick.received_ts > FUTURE_SKEW:
            reasons.add("future_time")
        outside = (
            band_pct is not None
            and prev_close is not None
            and abs(tick.price - prev_close) * 100 > band_pct * prev_close
        )
        if outside:
            reasons.add("outside_band")
        if not continuous:
            return frozenset(reasons)
        value, day = float(tick.price), tick.exchange_ts.astimezone(IST).date()
        habits = self._habits.get(tick.instrument)
        if habits is None or habits.day != day:
            self._habits[tick.instrument] = _Habits(
                day,
                tick.exchange_ts,
                value,
                None,
                deque(maxlen=self._history),
                deque(maxlen=self._history),
            )
            return frozenset(reasons)
        if len(habits.moves) >= _ENOUGH:
            limit = max(JUMP_MOVES * median(habits.moves), habits.reference * MIN_JUMP_PCT / 100)
        else:
            limit = float("inf")
        if tick.exchange_ts < habits.newest:
            reasons.add("backwards")  # checked, but a late price teaches nothing
            if abs(value - habits.reference) > limit:
                reasons.add("jump")
            return frozenset(reasons)
        if gap := (tick.exchange_ts - habits.newest).total_seconds():
            habits.gaps.append(gap)  # prints of one instant say nothing about the pace
        habits.newest = tick.exchange_ts
        if abs(value - habits.reference) <= limit:
            habits.moves.append(abs(value - habits.reference))
            habits.reference, habits.pending = value, None
        elif habits.pending is not None and abs(value - habits.pending) <= limit:
            habits.reference, habits.pending = value, None  # a second tick agrees: it is real
        else:
            habits.pending = value
            reasons.add("jump")
        return frozenset(reasons)

    def stale_limit(
        self, instrument: InstrumentId, default: timedelta, *, cap: timedelta | None = MAX_STALE
    ) -> timedelta:
        """Never below ``default``: a shorter limit would call ordinary pauses stale.

        Until a stock has shown its pace the limit is ``MAX_STALE``. At the open nobody knows yet
        which stocks are thin, and a shorter guess calls each of them stale between its first
        trades. A busy stock shows its pace within seconds, so the long limit is brief for it.
        """
        habits = self._habits.get(instrument)
        if habits is None or len(habits.gaps) < _ENOUGH:
            return max(default, MAX_STALE)
        usual = max(timedelta(seconds=GAP_MULTIPLE * median(habits.gaps)), default)
        return usual if cap is None else min(usual, max(cap, default))


class TickGate:
    """Fails closed: a tick it can't place in a known session is rejected, never guessed."""

    def __init__(
        self,
        calendar: MarketCalendar | None = None,
        *,
        closing_auction: Collection[InstrumentId] = (),
        max_clock_skew: timedelta = timedelta(seconds=5),
        jump_pct: Decimal = Decimal(20),
        dedupe_size: int = 2048,
        instruments: InstrumentMaster | None = None,
    ) -> None:
        self.instruments = instruments
        """With it, tick size, circuit band and the auction list follow each day's records."""
        self.calendar = calendar or MarketCalendar()
        self.closing_auction = frozenset(closing_auction)
        self._skew = max_clock_skew
        self._jump = jump_pct
        self._dedupe_size = dedupe_size
        self._recent: dict[InstrumentId, _Recent] = {}
        self.prev_close: dict[InstrumentId, Decimal] = {}
        self.prev_close_day: date | None = None
        """The one day ``prev_close`` belongs to. None means the caller keeps it current."""
        self._sessions: dict[tuple[date, bool], Session | None] = {}
        self._newest_day: date | None = None

    def session(self, instrument: InstrumentId, day: date) -> Session | None:
        record = None if self.instruments is None else self.instruments.find(instrument, day)
        auction = instrument in self.closing_auction or bool(record and record.closing_auction)
        key = (day, auction)
        if key not in self._sessions:
            self._sessions[key] = self.calendar.session(day, closing_auction=key[1])
        return self._sessions[key]

    def previous_close(self, instrument: InstrumentId, day: date) -> Decimal | None:
        if self.prev_close_day is not None and day != self.prev_close_day:
            return None  # an out of date figure is worse than none
        return self.prev_close.get(instrument)

    def check(self, tick: Tick) -> Accepted | Rejected:
        value = tick.price
        if not value.is_finite() or not 0 < value < MAX_PRICE or value != round(value, 4):
            return Rejected.BAD_PRICE
        day_volume = tick.day_volume or 0
        if not (0 <= tick.quantity < MAX_QUANTITY and 0 <= day_volume < MAX_QUANTITY):
            return Rejected.BAD_QUANTITY
        if tick.exchange_ts - tick.received_ts > self._skew:
            return Rejected.FUTURE
        day = tick.exchange_ts.astimezone(IST).date()
        if self._newest_day is not None and day < self._newest_day:
            return Rejected.OLD_DAY
        try:
            session = self.session(tick.instrument, day)
        except CalendarGap:
            return Rejected.NO_CALENDAR
        if session is None:
            return Rejected.OUTSIDE_SESSION
        phase = session.phase(tick.exchange_ts)
        if phase is Phase.CLOSED:
            return Rejected.OUTSIDE_SESSION
        key: object = (
            (day, tick.seq)
            if tick.seq is not None
            else (tick.exchange_ts, tick.price, tick.quantity)
        )
        recent = self._recent.get(tick.instrument)
        if recent is None:
            recent = self._recent[tick.instrument] = _Recent(self._dedupe_size)
        if not recent.add(key):
            return Rejected.DUPLICATE
        self._newest_day = day

        flags: set[Flag] = set()
        if tick.synthetic:
            flags.add(Flag.SYNTHETIC)
        if phase is Phase.CLOSING_AUCTION:
            flags.add(Flag.AUCTION)
        record = None if self.instruments is None else self.instruments.find(tick.instrument, day)
        if record and tick.price % record.tick_size:
            flags.add(Flag.OFF_TICK)
        limit = record.circuit_band_pct if record and record.circuit_band_pct else self._jump
        previous = self.previous_close(tick.instrument, day)
        if previous and abs(tick.price - previous) * 100 > previous * limit:
            flags.add(Flag.PRICE_JUMP)
        return Accepted(session, phase, frozenset(flags))


def missing_bars(
    bars: Iterable[TimeBar], session: Session, interval: timedelta, upto: datetime | None = None
) -> list[datetime]:
    """Period starts in continuous trading that have no bar. A quiet stock can have real ones."""
    have = {bar.start for bar in bars}
    end = min(session.close, upto) if upto else session.close
    start, missing = session.open, []
    while start + interval <= end:
        if start not in have:
            missing.append(start)
        start += interval
    return missing
