"""Builds bars that close by exchange time.

A bar closes once the watermark (the newest exchange time seen, or the time given to ``advance``)
passes its end by ``lateness``. A tick that arrives after that never edits the bar quietly: it
produces a ``correction`` event carrying the whole new bar with a higher ``revision``.
"""

from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Literal

from harness_market.ids import InstrumentId
from harness_market.quality import Accepted
from harness_market.session import Phase
from harness_market.types import Flag, Tick, TimeBar

_INHERITED = frozenset({Flag.SYNTHETIC, Flag.PRICE_JUMP, Flag.AUCTION, Flag.OFF_TICK})


@dataclass(frozen=True, slots=True)
class BarEvent:
    kind: Literal["closed", "correction"]
    bar: TimeBar


@dataclass(slots=True)
class _Building:
    instrument: InstrumentId
    start: datetime
    end: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    first: datetime
    last: datetime
    source: str
    volume: int = 0
    revision: int = 0
    closed: bool = False
    flags: set[Flag] = field(default_factory=set)

    def add(self, tick: Tick) -> None:
        if tick.exchange_ts < self.first:
            self.first, self.open = tick.exchange_ts, tick.price
        if tick.exchange_ts >= self.last:
            self.last, self.close = tick.exchange_ts, tick.price
        self.high = max(self.high, tick.price)
        self.low = min(self.low, tick.price)
        self.volume += tick.quantity


def interval_name(interval: timedelta) -> str:
    minutes, rest = divmod(int(interval.total_seconds()), 60)
    if minutes < 1 or rest:
        raise ValueError("A bar interval is a whole number of minutes.")
    return f"{minutes}m"


class BarBuilder:
    def __init__(
        self,
        interval: timedelta = timedelta(minutes=1),
        lateness: timedelta = timedelta(seconds=2),
    ) -> None:
        self.interval = interval
        self.name = interval_name(interval)
        self.lateness = lateness
        self.watermark: datetime | None = None
        self.too_late = 0
        self._since: datetime | None = None
        self._bars: dict[InstrumentId, dict[datetime, _Building]] = {}
        self._open: list[tuple[datetime, int, _Building]] = []
        self._order = itertools.count()
        self._gaps: list[tuple[datetime, datetime]] = []
        self._lost: datetime | None = None

    def add(self, tick: Tick, accepted: Accepted) -> list[BarEvent]:
        """Pre-open prices move the quote but belong to no bar."""
        events: list[BarEvent] = []
        session = accepted.session
        if accepted.phase is Phase.CONTINUOUS:
            # A trade stamped exactly at the close belongs to the last bar.
            steps = (tick.exchange_ts - session.open) // self.interval
            start = session.open + steps * self.interval
            if start >= session.close:
                start -= self.interval
            end = min(start + self.interval, session.close)
        elif accepted.phase is Phase.CLOSING_AUCTION and session.auction_end is not None:
            start, end = session.close, session.auction_end
        else:
            return self.advance(tick.exchange_ts)

        if self._since is not None and end <= self._since:
            # A period this builder never watched. A bar made of one stray tick (a broker's
            # "last trade" on connecting) would replace the whole one already saved.
            self.too_late += 1
            return self.advance(tick.exchange_ts)

        mine = self._bars.setdefault(tick.instrument, {})
        building = mine.get(start)
        if building is None:
            late = self.watermark is not None and end + self.lateness <= self.watermark
            building = _Building(
                instrument=tick.instrument,
                start=start,
                end=end,
                open=tick.price,
                high=tick.price,
                low=tick.price,
                close=tick.price,
                first=tick.exchange_ts,
                last=tick.exchange_ts,
                source=tick.source,
                closed=late,
            )
            mine[start] = building
            if not late:
                heapq.heappush(self._open, (end, next(self._order), building))
        building.add(tick)
        building.flags |= accepted.flags & _INHERITED
        if building.closed:
            building.revision += 1
            building.flags |= {Flag.CORRECTED, Flag.LATE}
            events.append(BarEvent("correction", self._publish(building)))
        events.extend(self.advance(tick.exchange_ts))
        return events

    def advance(self, watermark: datetime) -> list[BarEvent]:
        """Move exchange time forward and close every bar it has passed."""
        if self.watermark is not None and watermark <= self.watermark:
            return []
        previous, self.watermark = self.watermark, watermark
        events: list[BarEvent] = []
        while self._open and self._open[0][0] + self.lateness <= watermark:
            building = heapq.heappop(self._open)[2]
            building.closed = True
            events.append(BarEvent("closed", self._publish(building)))
        if previous is not None and previous.date() != watermark.date():
            self._forget(watermark.replace(hour=0, minute=0, second=0, microsecond=0))
        return events

    def flush(self) -> list[BarEvent]:
        """Close everything still open, at the end of a day or of a replay."""
        events = []
        while self._open:
            building = heapq.heappop(self._open)[2]
            building.closed = True
            events.append(BarEvent("closed", self._publish(building)))
        return events

    def watch_from(self, moment: datetime) -> None:
        """A live run calls this at its start. Periods that ended earlier are never built."""
        self._since = moment if self._since is None else max(self._since, moment)

    def lose(self, moment: datetime) -> None:
        """The feed is down from now on: bars closed before ``recover`` are flagged."""
        self._lost = self._lost or moment

    def recover(self, moment: datetime) -> None:
        if self._lost is not None:
            self.mark_gap(self._lost, max(self._lost, moment))
            self._lost = None

    def mark_gap(self, start: datetime, end: datetime) -> None:
        """Bars that overlap this period are flagged, because trades may be missing."""
        self._gaps.append((start, end))

    def current(self, instrument: InstrumentId) -> list[TimeBar]:
        """Today's bars for one instrument, closed and still open, oldest first."""
        mine = self._bars.get(instrument, {})
        return [self._publish(mine[start]) for start in sorted(mine)]

    def _publish(self, b: _Building) -> TimeBar:
        flags = set(b.flags)
        lost = self._lost is not None and self._lost < b.end
        if lost or any(start < b.end and end > b.start for start, end in self._gaps):
            flags.add(Flag.GAP)
        return TimeBar(
            instrument=b.instrument,
            interval=self.name,
            start=b.start,
            open=b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            volume=b.volume,
            source=b.source,
            revision=b.revision,
            flags=frozenset(flags),
        )

    def _forget(self, before: datetime) -> None:
        self.watch_from(before)
        self._bars = {
            who: {s: b for s, b in mine.items() if b.end >= before or not b.closed}
            for who, mine in self._bars.items()
        }
        self._gaps = [g for g in self._gaps if g[1] >= before]
