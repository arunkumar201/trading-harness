"""The live stream: latest prices in memory and bounded queues to every listener.

A listener gets one snapshot, then deltas. Each frame has a ``seq`` that goes up by one, so a
client that sees a jump asks for a new snapshot. A slow listener keeps only the newest quote per
instrument (the rest are counted as dropped). Bar events are never dropped quietly: a listener
that lets too many pile up is disconnected.
"""

from __future__ import annotations

import asyncio
import json
from collections import deque
from collections.abc import Awaitable, Callable, Collection
from typing import Any

from harness_market.bars import BarEvent
from harness_market.ids import InstrumentId
from harness_market.types import FeedEvent, Quote

Frame = dict[str, Any]


class Closed(Exception):
    """The subscription ended. The text says why."""


class Subscription:
    def __init__(
        self,
        hub: LiveHub,
        instruments: Collection[InstrumentId] | None,
        max_bars: int,
        bars: bool = True,
    ) -> None:
        self.instruments = None if instruments is None else frozenset(instruments)
        self.wants_bars = bars
        self.dropped = 0
        self.closed_reason: str | None = None
        self._hub = hub
        self._max_bars = max_bars
        self._quotes: dict[InstrumentId, Quote] = {}
        self._bars: deque[BarEvent] = deque()
        self._events: deque[FeedEvent] = deque(maxlen=20)
        self._taken: list[FeedEvent] = []
        self._ready = asyncio.Event()
        self._seq = 0
        self._snapshot_due = True

    def wants(self, instrument: InstrumentId) -> bool:
        return self.instruments is None or instrument in self.instruments

    def _quote(self, quote: Quote) -> None:
        if quote.instrument in self._quotes:
            self.dropped += 1
            self._hub.quotes_dropped += 1
        self._quotes[quote.instrument] = quote
        self._ready.set()

    def _bar(self, event: BarEvent) -> None:
        if len(self._bars) >= self._max_bars:
            self.close("too_slow")
            return
        self._bars.append(event)
        self._ready.set()

    def _event(self, event: FeedEvent) -> None:
        self._events.append(event)
        self._ready.set()

    def close(self, reason: str = "closed") -> None:
        if self.closed_reason is None:
            self.closed_reason = reason
            self._quotes.clear()
            self._bars.clear()
            self._hub._remove(self)
            self._ready.set()

    async def take(self) -> tuple[str, int, list[Quote], list[BarEvent]]:
        """Waits, then gives everything that arrived since the last call."""
        if not self._snapshot_due:
            while not (self._quotes or self._bars or self._events or self.closed_reason):
                self._ready.clear()
                await self._ready.wait()
        if self.closed_reason:
            raise Closed(self.closed_reason)
        kind = "delta"
        if self._snapshot_due:
            kind, self._snapshot_due = "snapshot", False
            self._quotes = {
                who: quote for who, quote in self._hub.latest.items() if self.wants(who)
            }
        quotes, self._quotes = self._quotes, {}
        bars, self._bars = self._bars, deque()
        self._taken = list(self._events)
        self._events.clear()
        self._seq += 1
        return kind, self._seq, list(quotes.values()), list(bars)

    async def get(self) -> Frame:
        kind, seq, quotes, bars = await self.take()
        frame = {
            "type": kind,
            "seq": seq,
            "quotes": [q.as_json() for q in quotes],
            "bars": [e.as_json() for e in bars],
        }
        if self._taken:
            frame["events"] = [e.as_json() for e in self._taken]
        return frame

    async def get_text(self) -> str:
        """The same frame as JSON. Each quote is encoded once for all listeners."""
        kind, seq, quotes, bars = await self.take()
        encoded = ",".join(self._hub.encode(q) for q in quotes)
        closed = json.dumps([e.as_json() for e in bars])
        health = ""
        if self._taken:
            health = f',"events":{json.dumps([e.as_json() for e in self._taken])}'
        return f'{{"type":"{kind}","seq":{seq},"quotes":[{encoded}],"bars":{closed}{health}}}'


class LiveHub:
    """Lives on one event loop. Publishing never blocks and never waits for a listener."""

    def __init__(self, max_bar_events: int = 5000) -> None:
        self.latest: dict[InstrumentId, Quote] = {}
        self.slow_disconnects = 0
        self.quotes_dropped = 0
        """Quotes replaced by a newer one before a slow listener read them."""
        self._max_bars = max_bar_events
        self._subscribers: set[Subscription] = set()
        # Who hears of a price, so that a tick costs nothing for those who didn't ask for it.
        self._to_all: set[Subscription] = set()
        self._to: dict[InstrumentId, set[Subscription]] = {}
        self._encoded: dict[InstrumentId, tuple[Quote, str]] = {}

    @property
    def subscribers(self) -> int:
        return len(self._subscribers)

    def subscribe(
        self, instruments: Collection[InstrumentId] | None = None, *, bars: bool = True
    ) -> Subscription:
        """With ``bars=False`` a listener can fall behind for any time: it only ever holds one
        quote per instrument."""
        sub = Subscription(self, instruments, self._max_bars, bars)
        self._subscribers.add(sub)
        if sub.instruments is None:
            self._to_all.add(sub)
        else:
            for who in sub.instruments:
                self._to.setdefault(who, set()).add(sub)
        return sub

    def _remove(self, sub: Subscription) -> None:
        self._subscribers.discard(sub)
        self._to_all.discard(sub)
        for who in sub.instruments or ():
            if listening := self._to.get(who):
                listening.discard(sub)
                if not listening:
                    del self._to[who]
        if sub.closed_reason == "too_slow":
            self.slow_disconnects += 1

    def encode(self, quote: Quote) -> str:
        cached = self._encoded.get(quote.instrument)
        if cached is None or cached[0] is not quote:
            cached = self._encoded[quote.instrument] = (quote, json.dumps(quote.as_json()))
        return cached[1]

    def publish_quote(self, quote: Quote) -> None:
        # Exchange time wins: a late tick must not replace a newer price.
        current = self.latest.get(quote.instrument)
        if current is not None and quote.exchange_ts < current.exchange_ts:
            return
        self.latest[quote.instrument] = quote
        for sub in self._to_all:
            sub._quote(quote)
        for sub in self._to.get(quote.instrument, ()):
            sub._quote(quote)

    def publish_event(self, event: FeedEvent) -> None:
        for sub in list(self._subscribers):
            sub._event(event)

    def publish_bar(self, event: BarEvent) -> None:
        for sub in list(self._subscribers):
            if sub.wants_bars and sub.wants(event.bar.instrument):
                sub._bar(event)


async def serve(
    subscription: Subscription,
    send: Callable[[str], Awaitable[None]],
    send_timeout: float = 5.0,
    min_interval: float = 0.05,
) -> str:
    """Push frames into ``send`` (a WebSocket's ``send_text``). Returns why it stopped.

    ``min_interval`` groups updates, so that fast markets don't use up the event loop.
    """
    try:
        while True:
            text = await subscription.get_text()
            async with asyncio.timeout(send_timeout):
                await send(text)
            await asyncio.sleep(min_interval)
    except Closed as ended:
        return str(ended)
    except TimeoutError:
        return "too_slow"
    finally:
        subscription.close()
