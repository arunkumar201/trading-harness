"""Live prices as the web app reads them: one answer, a stream of changes, and today's bars."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator, Iterable
from datetime import UTC, date, datetime
from typing import Any

from harness.market import DataMeta, MarketDataProvider, UnknownSymbol, listings
from harness_market import (
    Flag,
    InstrumentId,
    MarketCalendar,
    MarketFeed,
    Quality,
    Quote,
    TimeBar,
)
from harness_market.bars import resample
from harness_market.session import IST

from harness_api.http import dumps
from harness_api.market.channel import QuoteReader
from harness_api.market.feed import SampleSessions

KEEP_ALIVE_SECONDS = 15.0
_CHECK_SECONDS = 1.0  # how often a stream looks for prices that have grown old
_TOGETHER = 1 / 50
"""Changes within this many seconds of the last event share the next one. More often than this a
person sees no difference, and each event costs every open screen some work. After a quiet moment a
change goes out at once."""
_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "1h": 60}
_SINCE_START = "Open, high, low and volume count from when the live feed started."


class LivePrices:
    """``prices`` is the feed in this process, or a reader of the one in the market process."""

    def __init__(
        self, prices: MarketFeed | SampleSessions | QuoteReader, provider: MarketDataProvider
    ) -> None:
        self._prices = prices
        self._meta = provider.meta()
        self._known = frozenset(InstrumentId.of(i.symbol, i.exchange) for i in listings(provider))
        self._calendar = MarketCalendar()
        # The newest price of each stock as JSON, made once for all screens, with what it shows.
        self._written: dict[InstrumentId, tuple[Quote, Quality, bytes]] = {}
        self._abouts: tuple[date | None, bytes] = None, dumps(self._about(None, _SINCE_START))

    def named(self, symbols: str) -> frozenset[InstrumentId]:
        """From a comma list. Leaves out unknown ones: they can stay on a saved watchlist."""
        found = set()
        for name in symbols.upper().split(","):
            exchange, _, symbol = name.strip().rpartition(":")
            try:
                found.add(InstrumentId.of(symbol, exchange or "NSE"))
            except ValueError:
                continue
        return self._known & found

    def newest(self) -> tuple[datetime | None, bool]:
        """When the last price of any stock was made, and whether it is a made-up one."""
        latest = max(self._prices.hub.latest.values(), key=lambda q: q.exchange_ts, default=None)
        if latest is None:
            return None, False
        return latest.exchange_ts.astimezone(UTC), Flag.SYNTHETIC in latest.flags

    def batch(self, names: Iterable[InstrumentId]) -> dict[str, Any]:
        """Leaves out a stock with no price yet, or whose previous close isn't known."""
        quotes, newest = self._latest(names)
        return {
            "quotes": [
                self._view(q, self._prices.quality(q.instrument))
                for q in quotes
                if q.prev_close is not None
            ],
            "meta": self._about(newest, _SINCE_START),
        }

    def batch_json(self, names: Iterable[InstrumentId]) -> bytes:
        """The same as ``batch``, written out."""
        quotes, newest = self._latest(names)
        day = newest.astimezone(IST).date() if newest else None
        if self._abouts[0] != day:
            self._abouts = day, dumps(self._about(newest, _SINCE_START))
        written = b",".join([self._write(q) for q in quotes if q.prev_close is not None])
        return b'{"quotes":[%b],"meta":%b}' % (written, self._abouts[1])

    def _latest(self, names: Iterable[InstrumentId]) -> tuple[list[Quote], datetime | None]:
        latest = self._prices.hub.latest
        quotes = [latest[name] for name in sorted(names) if name in latest]
        return quotes, max((q.exchange_ts for q in quotes), default=None)

    def _write(self, quote: Quote) -> bytes:
        quality = self._prices.quality(quote.instrument)  # a price grows old without a change
        known = self._written.get(quote.instrument)
        if known is None or known[0] is not quote or known[1] != quality:
            known = quote, quality, dumps(self._view(quote, quality))
            self._written[quote.instrument] = known
        return known[2]

    async def events(
        self, names: frozenset[InstrumentId], keep_alive: float = KEEP_ALIVE_SECONDS
    ) -> AsyncGenerator[bytes]:
        """``quotes`` events: every price first, then those that changed or grew old.

        A client that reads slowly skips prices and always gets the newest.
        """
        listening = self._prices.hub.subscribe(names, bars=False)
        shown: dict[InstrumentId, Quality] = {}
        first, spoke, checked = True, time.monotonic(), time.monotonic()
        try:
            while True:
                changed: set[InstrumentId] = set()
                try:
                    async with asyncio.timeout(min(_CHECK_SECONDS, keep_alive)):
                        _, _, new, _ = await listening.take()
                    changed = {quote.instrument for quote in new}
                except TimeoutError:
                    pass  # no price changed
                now = time.monotonic()
                if now - checked >= _CHECK_SECONDS:
                    checked = now
                    changed |= {
                        who for who, last in shown.items() if self._prices.quality(who) != last
                    }
                if changed or first:
                    shown |= {who: self._prices.quality(who) for who in changed}
                    first, spoke = False, now
                    yield b"event: quotes\ndata: " + self.batch_json(changed) + b"\n\n"
                    await asyncio.sleep(_TOGETHER)
                elif now - spoke >= keep_alive:
                    spoke = now
                    yield b": still working\n\n"
        finally:
            listening.close()

    def bars(self, symbol: str, interval: str) -> dict[str, Any]:
        """Bars of the newest day the feed saw, from when it started. The last is still open."""
        name = InstrumentId.of(symbol)
        if name not in self._known:
            raise UnknownSymbol(f"There is no stock named {symbol}.")
        found: list[TimeBar] = self._prices.builder.current(name)
        if interval != "1m":
            found = resample(found, _MINUTES[interval], self._calendar)
        issues = []
        if found:
            start = found[0].start.astimezone(IST)
            session = self._calendar.session(start.date())
            if session is not None and start > session.open:
                issues.append(f"The first bar is at {start:%H:%M} IST. Earlier ones aren't kept.")
        if any(Flag.GAP in bar.flags for bar in found):
            issues.append("The feed was not there all the time, so some bars may miss trades.")
        return {
            "symbol": symbol,
            "interval": interval,
            "bars": [
                {
                    "time": bar.start.astimezone(UTC),
                    "open": float(bar.open),
                    "high": float(bar.high),
                    "low": float(bar.low),
                    "close": float(bar.close),
                    "volume": bar.volume,
                }
                for bar in found
            ],
            "meta": self._about(found[-1].start if found else None, *issues),
        }

    def _view(self, quote: Quote, quality: Quality) -> dict[str, Any]:
        def number(value: Any) -> float:
            return float(quote.price if value is None else value)

        return {
            "symbol": quote.instrument.key,
            "last": float(quote.price),
            "open": number(quote.day_open),
            "high": number(quote.day_high),
            "low": number(quote.day_low),
            "prev_close": number(quote.prev_close),
            "volume": quote.day_volume,
            "time": quote.exchange_ts.astimezone(UTC),
            "quality": quality,
        }

    def _about(self, newest: Any, *issues: str) -> DataMeta:
        return self._meta.model_copy(
            update={
                "as_of": newest.astimezone(IST).date() if newest else None,
                "issues": [*self._meta.issues, *issues],
            }
        )
