"""Runs one provider's stream through the checks into bars, the hub and the store.

Nothing on this path calls a model, the network or a database. Bars go to the store from a
separate task; if writing fails, prices keep streaming and ``recording`` turns False.
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime, timedelta

from harness_market.bars import BarBuilder, BarEvent
from harness_market.ids import InstrumentId
from harness_market.live import LiveHub
from harness_market.providers.base import TickSource
from harness_market.quality import Rejected, TickGate
from harness_market.session import IST, CalendarGap, Phase
from harness_market.store import BarStore
from harness_market.types import Quote, Tick, TimeBar

log = logging.getLogger(__name__)


class MarketFeed:
    def __init__(
        self,
        source: TickSource,
        instruments: Sequence[InstrumentId],
        *,
        gate: TickGate | None = None,
        hub: LiveHub | None = None,
        builder: BarBuilder | None = None,
        store: BarStore | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(IST),
        stale_after: timedelta = timedelta(seconds=15),
        max_unwritten: int = 100_000,
    ) -> None:
        if store is not None and store.synthetic != source.synthetic:
            raise ValueError("Sample prices and real prices must use different stores.")
        self.source = source
        self.instruments = list(instruments)
        self.gate = gate or TickGate()
        self.hub = hub or LiveHub()
        self.builder = builder or BarBuilder()
        self.store = store
        self.clock = clock
        self.stale_after = stale_after
        self.counts: Counter[str] = Counter()
        self.recording = store is not None
        self.connected = False
        self.last_received: datetime | None = None
        self._unwritten: list[TimeBar] = []
        self._max_unwritten = max_unwritten
        self._volume: dict[InstrumentId, tuple[date, int]] = {}

    def load_previous_closes(self, daily: Iterable[TimeBar]) -> None:
        """Give quotes their previous close and switch on the price jump flag."""
        today = self.clock().astimezone(IST).date()
        for bar in sorted(daily, key=lambda b: b.start):
            if bar.start.astimezone(IST).date() < today:
                self.gate.prev_close[bar.instrument] = bar.close

    def on_tick(self, tick: Tick) -> None:
        self.last_received = tick.received_ts
        verdict = self.gate.check(tick)
        if isinstance(verdict, Rejected):
            self.counts[f"rejected_{verdict.value}"] += 1
            return
        self.counts["accepted"] += 1
        day = verdict.session.day
        seen_day, volume = self._volume.get(tick.instrument, (day, 0))
        volume = tick.quantity + (volume if seen_day == day else 0)
        self._volume[tick.instrument] = (day, volume)
        self.hub.publish_quote(
            Quote(
                instrument=tick.instrument,
                price=tick.price,
                exchange_ts=tick.exchange_ts,
                received_ts=tick.received_ts,
                phase=verdict.phase,
                source=tick.source,
                day_volume=volume,
                prev_close=self.gate.prev_close.get(tick.instrument),
                flags=verdict.flags,
            )
        )
        self._emit(self.builder.add(tick, verdict))

    def _emit(self, events: list[BarEvent]) -> None:
        for event in events:
            self.counts[f"bars_{event.kind}"] += 1
            self.hub.publish_bar(event)
            if self.store is not None:
                self._unwritten.append(event.bar)
        overflow = len(self._unwritten) - self._max_unwritten
        if overflow > 0:
            del self._unwritten[:overflow]
            self.counts["bars_lost"] += overflow

    async def write_pending(self) -> None:
        if self.store is None or not self._unwritten:
            return
        batch, self._unwritten = self._unwritten, []
        try:
            await asyncio.to_thread(self.store.write, batch)
        except Exception:
            log.exception("market_store_write_failed bars=%d", len(batch))
            self.counts["write_failures"] += 1
            self.recording = False
            self._unwritten[:0] = batch
        else:
            self.recording = True

    def is_stale(self, instrument: InstrumentId, now: datetime | None = None) -> bool:
        """True when the market is open for it and its price is old or missing."""
        now = now or self.clock()
        try:
            session = self.gate.session(instrument, now.astimezone(IST).date())
        except CalendarGap:
            return True
        quote = self.hub.latest.get(instrument)
        if session is None or session.phase(now) is not Phase.CONTINUOUS:
            return quote is None
        return quote is None or now - quote.exchange_ts > self.stale_after

    def health(self) -> dict[str, object]:
        now = self.clock()
        age = None if self.last_received is None else (now - self.last_received).total_seconds()
        return {
            "source": self.source.name,
            "synthetic": self.source.synthetic,
            "connected": self.connected,
            "recording": self.recording,
            "feed_age_seconds": age,
            "instruments": len(self.instruments),
            "stale_instruments": sum(self.is_stale(i, now) for i in self.instruments),
            "listeners": self.hub.subscribers,
            "slow_disconnects": self.hub.slow_disconnects,
            "counts": {**self.counts, "too_late": self.builder.too_late},
        }

    async def run(self, *, reconnect: bool = True, tick_every: float = 1.0) -> None:
        """Run until cancelled. With ``reconnect=False`` (replays) stop when the source ends."""
        keeper = asyncio.create_task(self._keep(tick_every, live=reconnect))
        delay = 1.0
        # A live run starts part way through a minute, so that minute's bar has a gap.
        lost_at = self.clock() if reconnect else None
        try:
            while True:
                try:
                    async for tick in self.source.stream(self.instruments):
                        if lost_at is not None:
                            self.builder.mark_gap(lost_at, tick.exchange_ts)
                            lost_at = None
                        self.connected, delay = True, 1.0
                        self.on_tick(tick)
                except Exception:  # whatever the provider did, keep the feed alive
                    log.exception("market_feed_failed")
                    self.counts["disconnects"] += 1
                self.connected = False
                if not reconnect:
                    break
                lost_at = lost_at or self.clock()
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)
        finally:
            keeper.cancel()
            await asyncio.gather(keeper, return_exceptions=True)
            if not reconnect:
                self._emit(self.builder.flush())
            await self.write_pending()

    async def _keep(self, every: float, *, live: bool) -> None:
        """Writes bars out, and in a live run closes bars of stocks that have gone quiet."""
        while True:
            await asyncio.sleep(every)
            if live and self.connected:
                self._emit(self.builder.advance(self.clock()))
            await self.write_pending()
