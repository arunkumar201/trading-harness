"""Runs one provider's stream through the checks into bars, the hub and the store.

Nothing on this path calls a model, the network or a database. Bars go to the store from a
separate task; if writing fails, prices keep streaming and ``recording`` turns False.
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter, deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from time import perf_counter

from harness_market.bars import BarBuilder, BarEvent
from harness_market.corporate_actions import CorporateAction, adjust
from harness_market.ids import InstrumentId
from harness_market.live import LiveHub
from harness_market.providers.base import TickSource
from harness_market.quality import MAX_STALE, Accepted, QualityRules, Rejected, TickGate
from harness_market.session import IST, CalendarGap, Phase
from harness_market.store import BarStore
from harness_market.types import FeedEvent, Flag, Quality, Quote, Tick, TimeBar

log = logging.getLogger(__name__)

# The whole feed is called stale or recovered only after this long, so it does not flicker.
HEALTH_WAIT = timedelta(seconds=5)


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
        close_delay: timedelta = timedelta(seconds=3),
        compact_after: time = time(15, 45),
        silent_after: timedelta = timedelta(seconds=30),
        refused_after: int = 20,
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
        self.close_delay = close_delay
        self.compact_after = compact_after
        self.silent_after = silent_after
        self.refused_after = refused_after
        self._refused_in_a_row = 0
        self._last_refusal: Rejected | None = None
        self._compacted: date | None = None
        self.counts: Counter[str] = Counter()
        self.recording = store is not None
        self.connected = False
        self.last_received: datetime | None = None
        self._unwritten: list[TimeBar] = []
        self._max_unwritten = max_unwritten
        self._volume: dict[InstrumentId, tuple[date, int]] = {}
        self._range: dict[InstrumentId, tuple[date, Decimal, Decimal, Decimal]] = {}
        self.rules = QualityRules()
        self.events: deque[FeedEvent] = deque(maxlen=100)
        self._feed_stale = False
        self._health_day: date | None = None
        self._changing_since: datetime | None = None
        self._quote_seq: Counter[InstrumentId] = Counter()
        self._publish_times: deque[float] = deque(maxlen=1000)

    def load_previous_closes(
        self, daily: Iterable[TimeBar], *, actions: Sequence[CorporateAction] = ()
    ) -> None:
        """Give quotes their previous close and switch on the price jump flag.

        Pass the day's ``actions``, or every price of a stock that split looks far outside
        its band.
        """
        today = self.clock().astimezone(IST).date()
        day = today
        try:
            while not self.gate.calendar.is_trading_day(day):
                day += timedelta(days=1)
        except CalendarGap:
            pass
        self.gate.prev_close_day = day
        last: dict[InstrumentId, TimeBar] = {}
        for bar in sorted(daily, key=lambda b: b.start):
            if bar.start.astimezone(IST).date() < today:
                last[bar.instrument] = bar
        for who, bar in last.items():
            adjusted = adjust([bar], actions, self.clock(), include_dividends=False)
            self.gate.prev_close[who] = adjusted.bars[0].close

    def on_tick(self, tick: Tick) -> None:
        began = perf_counter()
        self.last_received = tick.received_ts
        # Real and sample prices are never mixed, whatever a provider sends.
        mixed = tick.synthetic != self.source.synthetic
        verdict = Rejected.MIXED if mixed else self.gate.check(tick)
        if isinstance(verdict, Rejected):
            self.counts[f"rejected_{verdict.value}"] += 1
            self._refused_in_a_row += 1
            self._last_refusal = verdict
            return
        self.counts["accepted"] += 1
        self._refused_in_a_row = 0
        # Only now is the feed known to be back: a stale tick would end the gap too early.
        self.builder.recover(tick.received_ts)
        day = verdict.session.day
        verdict, quality = self._judge(tick, verdict)
        seen_day, volume = self._volume.get(tick.instrument, (day, 0))
        volume = tick.quantity + (volume if seen_day == day else 0)
        if tick.day_volume is not None:
            volume = tick.day_volume
        self._volume[tick.instrument] = (day, volume)
        first, high, low = self._day_range(tick, day, verdict.phase)
        self._quote_seq[tick.instrument] += 1
        self.hub.publish_quote(
            Quote(
                instrument=tick.instrument,
                price=tick.price,
                exchange_ts=tick.exchange_ts,
                received_ts=tick.received_ts,
                phase=verdict.phase,
                source=tick.source,
                day_volume=volume,
                prev_close=self.gate.previous_close(tick.instrument, day),
                flags=verdict.flags,
                seq=self._quote_seq[tick.instrument],
                quality=quality,
                day_open=first,
                day_high=high,
                day_low=low,
            )
        )
        self._publish_times.append((perf_counter() - began) * 1000)
        self._emit(self.builder.add(tick, verdict))

    def _day_range(
        self, tick: Tick, day: date, phase: Phase
    ) -> tuple[Decimal, Decimal, Decimal] | tuple[None, None, None]:
        """Today's open, high and low so far. Like the bars, they leave out pre-open prices."""
        if phase is Phase.PRE_OPEN:
            return None, None, None
        seen_day, first, high, low = self._range.get(
            tick.instrument, (day, tick.price, tick.price, tick.price)
        )
        if seen_day != day:
            first = high = low = tick.price
        high, low = max(high, tick.price), min(low, tick.price)
        self._range[tick.instrument] = (day, first, high, low)
        return first, high, low

    def _judge(self, tick: Tick, verdict: Accepted) -> tuple[Accepted, Quality]:
        day = verdict.session.day
        master = self.gate.instruments
        record = None if master is None else master.find(tick.instrument, day)
        reasons = self.rules.observe(
            tick,
            continuous=verdict.phase is Phase.CONTINUOUS,
            band_pct=None if record is None else record.circuit_band_pct,
            prev_close=self.gate.previous_close(tick.instrument, day),
        )
        for reason in reasons:
            self.counts[f"suspect_{reason}"] += 1
        # A late tick is ordinary and its bar already says "corrected", so it is only counted:
        # its quote is older than the one on show and is never published.
        if reasons - {"backwards"}:
            flagged = replace(verdict, flags=verdict.flags | {Flag.SUSPECT})
            return flagged, Quality.SUSPECT
        return verdict, Quality.SIMULATED if self.source.synthetic else Quality.OK

    def quality(self, instrument: InstrumentId, now: datetime | None = None) -> Quality:
        """How far the latest price can be trusted now."""
        if self.is_stale(instrument, now):
            return Quality.STALE
        return self.hub.latest[instrument].quality

    def watch_health(self) -> None:
        """Say when most of today's stocks stop updating at once, and when they are back."""
        now = self.clock()
        today = now.astimezone(IST).date()
        if today != self._health_day:  # yesterday's state says nothing about today
            self._health_day, self._feed_stale, self._changing_since = today, False, None
        if not self._trading(now):
            self._changing_since = None
            return
        active = [
            who
            for who, quote in self.hub.latest.items()
            if quote.exchange_ts.astimezone(IST).date() == today
        ]
        # For the whole feed each stock is judged by its own pace, without the one minute cap:
        # a list of thin stocks is not a broken feed.
        stale = sum(self.is_stale(who, now, cap=None) for who in active)
        if not active or (stale * 2 > len(active)) == self._feed_stale:
            self._changing_since = None
            return
        self._changing_since = self._changing_since or now
        if now - self._changing_since < HEALTH_WAIT:
            return
        self._feed_stale, self._changing_since = not self._feed_stale, None
        kind = "feed.stale" if self._feed_stale else "feed.recovered"
        event = FeedEvent(kind, now, stale, len(active))
        self.events.append(event)
        self.hub.publish_event(event)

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
        except OSError:
            self._keep_for_later(batch)
        except Exception:
            # Something in the batch can't be stored. Save the rest and drop only that.
            log.exception("market_store_write_failed bars=%d", len(batch))
            self.counts["write_failures"] += 1
            for number, bar in enumerate(batch):
                try:
                    await asyncio.to_thread(self.store.write, [bar])
                except OSError:
                    self._keep_for_later(batch[number:])
                    return
                except Exception:
                    log.exception("market_bar_dropped instrument=%s", bar.instrument)
                    self.counts["bars_lost"] += 1
            self.recording = True
        else:
            self.recording = True

    def _keep_for_later(self, batch: list[TimeBar]) -> None:
        log.warning("market_store_unavailable bars=%d", len(batch))
        self.counts["write_failures"] += 1
        self.recording = False
        self._unwritten[:0] = batch

    def is_stale(
        self,
        instrument: InstrumentId,
        now: datetime | None = None,
        *,
        cap: timedelta | None = MAX_STALE,
    ) -> bool:
        """During trading: the price is old. Otherwise: it, or the feed, missed the last close."""
        now = (now or self.clock()).astimezone(IST)
        quote = self.hub.latest.get(instrument)
        if quote is None or quote.quality is Quality.STALE or self.last_received is None:
            return True
        day = now.date()
        try:
            for _ in range(15):
                session = self.gate.session(instrument, day)
                if session is not None and session.phase(now) is Phase.CONTINUOUS:
                    if quote.exchange_ts.astimezone(IST).date() < day:
                        return True
                    limit = self.rules.stale_limit(instrument, self.stale_after, cap=cap)
                    # The pause between the pre-open auction and the open is not age.
                    return now - max(quote.exchange_ts, session.open) > limit
                if session is not None and session.close <= now:
                    missed_day = quote.exchange_ts.astimezone(IST).date() < day
                    frozen = quote.exchange_ts < session.close - timedelta(minutes=30)
                    died = self.last_received < session.close - self.stale_after
                    return missed_day or frozen or died
                day -= timedelta(days=1)
        except CalendarGap:
            return True
        return True

    def silent(self, now: datetime | None = None) -> bool:
        """The market is open and the connection is up, but nothing has arrived for a while."""
        now = now or self.clock()
        since = self._quiet_since(now)
        return self.connected and since is not None and now - since > self.silent_after

    def _quiet_since(self, now: datetime) -> datetime | None:
        """When the current silence began, counting only time the market has been open."""
        if self.last_received is None or not self._trading(now):
            return None
        session = self.gate.calendar.session(now.astimezone(IST).date())
        return None if session is None else max(self.last_received, session.open)

    def problem(self) -> str | None:
        """Why prices can't be trusted although the connection looks fine, as a sentence."""
        now = self.clock()
        day = now.astimezone(IST).date()
        try:
            self.gate.calendar.session(day)
        except CalendarGap:
            return f"There is no NSE holiday list for {day.year}, so every price is refused."
        since = self._quiet_since(now)
        if self.silent(now) and since is not None:
            seconds = int((now - since).total_seconds())
            return f"No price has arrived for {seconds} seconds."
        if self._feed_stale and self._trading(now):
            return "Most stocks have stopped updating."
        refused = self._last_refusal
        if refused is None or self._refused_in_a_row < self.refused_after:
            return None
        if refused is Rejected.OUTSIDE_SESSION and not self._trading(now):
            return None  # the market is shut, so refusing is right
        return f"Every recent price was refused: {refused.value}."

    def health(self) -> dict[str, object]:
        now = self.clock()
        age = None if self.last_received is None else (now - self.last_received).total_seconds()
        return {
            "source": self.source.name,
            "synthetic": self.source.synthetic,
            "connected": self.connected,
            "recording": self.recording,
            "feed_age_seconds": age,
            "problem": self.problem(),
            "instruments": len(self.instruments),
            "stale_instruments": sum(self.is_stale(i, now) for i in self.instruments),
            "listeners": self.hub.subscribers,
            "slow_disconnects": self.hub.slow_disconnects,
            "quotes_dropped_total": self.hub.quotes_dropped,
            "publish_ms": self._publish_ms(),
            "counts": {**self.counts, "too_late": self.builder.too_late},
        }

    def _publish_ms(self) -> dict[str, float]:
        """Time from handing a tick to the feed until its quote is out, over the last 1000."""
        times = sorted(self._publish_times)
        if not times:
            return {"p50": 0.0, "p99": 0.0}
        return {"p50": times[len(times) // 2], "p99": times[len(times) * 99 // 100]}

    def _trading(self, moment: datetime) -> bool:
        """True when at least one watched stock is in continuous trading."""
        local = moment.astimezone(IST)
        try:
            sessions = [self.gate.session(who, local.date()) for who in self.instruments]
        except CalendarGap:
            return False
        return any(s is not None and s.phase(local) is Phase.CONTINUOUS for s in sessions)

    async def run(self, *, reconnect: bool = True, tick_every: float = 1.0) -> None:
        """Run until cancelled. With ``reconnect=False`` (replays) stop when the source ends."""
        keeper = asyncio.create_task(self._keep(tick_every, live=reconnect))
        delay = 1.0
        # A live run starts part way through a minute, so that minute's bar has a gap.
        if reconnect:
            started = self.clock()
            self.builder.watch_from(started)
            if self._trading(started):
                # Started part way through the day, so the first bars are incomplete.
                self.builder.lose(started)
        try:
            while True:
                try:
                    async for tick in self.source.stream(self.instruments):
                        self.connected, delay = True, 1.0
                        self.on_tick(tick)
                except Exception:  # whatever the provider did, keep the feed alive
                    log.exception("market_feed_failed")
                    self.counts["disconnects"] += 1
                self.connected = False
                if not reconnect:
                    break
                self._mark_old()
                self.builder.lose(self.clock())
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)
        finally:
            keeper.cancel()
            await asyncio.gather(keeper, return_exceptions=True)
            if reconnect:
                self._emit(self.builder.advance(self.clock()))
            else:
                self._emit(self.builder.flush())
            await self.write_pending()

    def _mark_old(self) -> None:
        """The connection is gone: say again every price that may move meanwhile, as stale. Only a
        newer one replaces it. A stock whose market is shut keeps its last price."""
        now = self.clock().astimezone(IST)
        for who, quote in list(self.hub.latest.items()):
            try:
                session = self.gate.session(who, now.date())
            except CalendarGap:
                continue  # stale already, see ``is_stale``
            shut = session is None or session.phase(now) is Phase.CLOSED
            if shut or quote.quality is Quality.STALE:
                continue
            self._quote_seq[who] += 1
            old = replace(quote, quality=Quality.STALE, seq=self._quote_seq[who])
            self.hub.publish_quote(old)

    async def _keep(self, every: float, *, live: bool) -> None:
        """Writes bars out. In a live run, also closes bars when no tick does it: a quiet
        stock, a feed that is down, or the end of the day."""
        while True:
            await asyncio.sleep(every)
            if live:
                self._close_quiet_bars()
                self.watch_health()
            await self.write_pending()
            if live:
                await self._compact_after_close()

    def _close_quiet_bars(self) -> None:
        now = self.clock()
        upto = now - self.close_delay
        heard, since = self.last_received, self._quiet_since(now)
        if self.silent(now) and since is not None:
            self.builder.lose(since)  # the bars closed from here on say that trades are missing
        elif (
            self.connected
            and heard is not None
            and self._trading(now)
            and now - heard > self.close_delay
        ):
            upto = heard  # a short pause: don't close past what we heard until it speaks again
        self._emit(self.builder.advance(upto))

    async def _compact_after_close(self) -> None:
        now = self.clock().astimezone(IST)
        if self.store is None or self._compacted == now.date() or now.time() < self.compact_after:
            return
        try:
            await asyncio.to_thread(self.store.compact, self.builder.name, now.date())
        except OSError:
            log.exception("market_compact_failed")
        self._compacted = now.date()
