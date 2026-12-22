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
from harness_market.types import Quote

Frame = dict[str, Any]


class Closed(Exception):
    """The subscription ended. The text says why."""


class Subscription:
    def __init__(
        self, hub: LiveHub, instruments: Collection[InstrumentId] | None, max_bars: int
    ) -> None:
        self.instruments = None if instruments is None else frozenset(instruments)
        self.dropped = 0
        self.closed_reason: str | None = None
        self._hub = hub
        self._max_bars = max_bars
        self._quotes: dict[InstrumentId, Quote] = {}
        self._bars: deque[BarEvent] = deque()
        self._ready = asyncio.Event()
        self._seq = 0
        self._snapshot_due = True

    def wants(self, instrument: InstrumentId) -> bool:
        return self.instruments is None or instrument in self.instruments

    def _quote(self, quote: Quote) -> None:
        if quote.instrument in self._quotes:
            self.dropped += 1
        self._quotes[quote.instrument] = quote
        self._ready.set()

    def _bar(self, event: BarEvent) -> None:
        if len(self._bars) >= self._max_bars:
            self.close("too_slow")
            return
        self._bars.append(event)
        self._ready.set()

    def close(self, reason: str = "closed") -> None:
        if self.closed_reason is None:
            self.closed_reason = reason
            self._quotes.clear()
            self._bars.clear()
            self._hub._remove(self)
            self._ready.set()

    async def get(self) -> Frame:
        """The next frame: everything that arrived since the last one."""
        if not self._snapshot_due:
            while not (self._quotes or self._bars or self.closed_reason):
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
        self._seq += 1
        return {
            "type": kind,
            "seq": self._seq,
            "quotes": [q.as_json() for q in quotes.values()],
            "bars": [{"kind": e.kind, **e.bar.as_json()} for e in bars],
        }


class LiveHub:
    """Lives on one event loop. Publishing never blocks and never waits for a listener."""

    def __init__(self, max_bar_events: int = 5000) -> None:
        self.latest: dict[InstrumentId, Quote] = {}
        self.slow_disconnects = 0
        self._max_bars = max_bar_events
        self._subscribers: set[Subscription] = set()

    @property
    def subscribers(self) -> int:
        return len(self._subscribers)

    def subscribe(self, instruments: Collection[InstrumentId] | None = None) -> Subscription:
        sub = Subscription(self, instruments, self._max_bars)
        self._subscribers.add(sub)
        return sub

    def _remove(self, sub: Subscription) -> None:
        self._subscribers.discard(sub)
        if sub.closed_reason == "too_slow":
            self.slow_disconnects += 1

    def publish_quote(self, quote: Quote) -> None:
        # Exchange time wins: a late tick must not replace a newer price.
        current = self.latest.get(quote.instrument)
        if current is not None and quote.exchange_ts < current.exchange_ts:
            return
        self.latest[quote.instrument] = quote
        for sub in self._subscribers:
            if sub.wants(quote.instrument):
                sub._quote(quote)

    def publish_bar(self, event: BarEvent) -> None:
        for sub in list(self._subscribers):
            if sub.wants(event.bar.instrument):
                sub._bar(event)


async def serve(
    subscription: Subscription, send: Callable[[str], Awaitable[None]], send_timeout: float = 5.0
) -> str:
    """Push frames into ``send`` (a WebSocket's ``send_text``). Returns why it stopped."""
    try:
        while True:
            frame = await subscription.get()
            async with asyncio.timeout(send_timeout):
                await send(json.dumps(frame, separators=(",", ":")))
    except Closed as ended:
        return str(ended)
    except TimeoutError:
        return "too_slow"
    finally:
        subscription.close()
