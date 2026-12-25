"""Runs the engine: loads history, reads the live feed and pushes changes to listeners.

The feed is anything with ``quotes()``. Listeners get the newest analysis of each instrument that
changed, at most once per ``interval``, so a slow listener never builds up a queue.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Collection
from datetime import date, datetime, timedelta
from typing import Protocol

from harness.calendar import IST
from harness.domain import InstrumentId, company_of
from harness.market import Instrument, MarketDataProvider, UnknownSymbol, listings
from harness.tools import ToolError
from oq_core.calendar import NSE_CLOSE
from pydantic import BaseModel

from harness_analysis.engine import LiveAnalysisEngine
from harness_analysis.types import Analysis, Event, LiveQuote

log = logging.getLogger(__name__)

HISTORY_DAYS = 600
VIEWS_PER_TURN = 20  # then let prices and other requests run


class QuoteFeed(Protocol):
    def quotes(self) -> AsyncIterator[LiveQuote]: ...


def _name(instrument: Instrument) -> str:
    return str(InstrumentId.of(instrument.symbol, instrument.exchange))


class Update(BaseModel):
    analyses: list[Analysis]
    events: list[Event]


class _Listener:
    def __init__(self, wanted: Collection[str] | None) -> None:
        self.wanted = None if wanted is None else frozenset(wanted)
        self.changed: set[str] = set()
        self.wake = asyncio.Event()
        self.closed = False


Profile = Callable[[str, date], "list[float] | None"]
"""The usual volume by minute of one instrument, from days before the given date."""


class AnalysisService:
    """``clock`` is the price feed's clock. Give it when a feed runs, so that today's bar is
    built from the feed and not also taken from history. ``profile`` is optional."""

    def __init__(
        self,
        provider: MarketDataProvider,
        engine: LiveAnalysisEngine,
        *,
        interval: float = 0.02,
        clock: Callable[[], datetime] | None = None,
        profile: Profile | None = None,
    ) -> None:
        self.provider = provider
        self.engine = engine
        self._interval = interval
        self._clock = clock
        self._profile = profile
        self._to_all: set[_Listener] = set()
        self._to: dict[str, set[_Listener]] = {}
        self._listed: list[Instrument] = []
        self._by_company: dict[str, list[Instrument]] = {}
        self.feed_error: str | None = None
        self.feed_running = False

    # --- history ----------------------------------------------------------------------------

    def _trading_day(self) -> date | None:
        """The day the feed is still adding to, if any."""
        if self._clock is None:
            return None
        now = self._clock().astimezone(IST)
        return now.date() if now.time() < NSE_CLOSE else None

    def _load(self, name: str, symbol: str) -> None:
        since = self.provider.last_session() - timedelta(days=HISTORY_DAYS)
        bars, meta = self.provider.bars(symbol, start=since)
        today = self._trading_day()
        if today is not None:
            bars = [bar for bar in bars if bar.date < today]
        if not bars or self.engine.is_live(name):
            return
        usual = None
        if self._profile is not None:
            usual = self._profile(name, today or self.provider.last_session() + timedelta(days=1))
        self.engine.load(
            name, bars, profile=usual, synthetic=meta.synthetic, adjusted=meta.adjusted
        )

    def _companies(self) -> dict[str, list[Instrument]]:
        """The listings of each company. Sorted again only when the provider's list changes."""
        listed = listings(self.provider)
        if listed != self._listed:
            by_company: dict[str, list[Instrument]] = {}
            for instrument in listed:
                by_company.setdefault(company_of(instrument.symbol), []).append(instrument)
            self._by_company, self._listed = by_company, listed
        return self._by_company

    async def ensure(self, symbol: str) -> str:
        """Load ``SYMBOL`` or ``EXCHANGE:SYMBOL`` if needed and return its full name."""
        exchange, _, bare = symbol.strip().upper().rpartition(":")
        by_company = await asyncio.to_thread(self._companies)
        found = [i for i in by_company.get(bare, ()) if exchange in ("", i.exchange)]
        if not found:
            asked = symbol.strip().upper()
            if not self.provider.synthetic:
                if not by_company:  # raises when no price is stored at all, and says so
                    await asyncio.to_thread(self.provider.last_session)
                # The share may well be listed: the price list has only what has a price.
                raise UnknownSymbol(f"There are no prices for {asked}.")
            demo = f" Sample data has only made-up companies, such as {self._listed[0].symbol}."
            raise UnknownSymbol(f"There is no stock named {asked}.{demo}")
        chosen = min(found, key=lambda i: i.exchange != "NSE")
        name = _name(chosen)
        session = self.engine.session_of(name)
        # A live instrument rolls over by itself. Others reload when a new day's prices arrive.
        if session is None or (
            not self.engine.is_live(name) and session < self.provider.last_session()
        ):
            await asyncio.to_thread(self._load, name, chosen.symbol)
        if name not in self.engine:
            raise ToolError(f"There is no price history for {name} yet.")
        return name

    def watch_all(self) -> list[str]:
        """Load every instrument, so that the feed's prices have somewhere to go and a scan
        covers the whole market."""
        names = []
        for instrument in self.provider.instruments():
            name = _name(instrument)
            try:
                self._load(name, instrument.symbol)
            except ToolError:
                log.warning("analysis_no_history instrument=%s", name)
                continue
            names.append(name)
        return names

    # --- on and off -------------------------------------------------------------------------

    def switch(self, on: bool) -> None:
        """Off, it looks for no changes and its listeners end. Prices are still followed, for
        whoever asks only for a price."""
        self.engine.watch(on)
        if not on:
            for listener in self._to_all.union(*self._to.values()):
                listener.closed = True
                listener.wake.set()

    # --- live -------------------------------------------------------------------------------

    def ingest(self, quote: LiveQuote) -> bool:
        if not self.engine.on_quote(quote):
            return False
        for listeners in (self._to_all, self._to.get(quote.instrument, ())):
            for listener in listeners:
                listener.changed.add(quote.instrument)
                listener.wake.set()
        return True

    async def run(self, feed: QuoteFeed) -> None:
        """Read the feed until it ends. Reconnecting is the feed's job."""
        self.feed_running, self.feed_error = True, None
        try:
            async for quote in feed.quotes():
                self.ingest(quote)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self.feed_error = f"The live feed stopped ({type(error).__name__})."
            log.exception("analysis_feed_failed")
        finally:
            self.feed_running = False

    async def views(self, names: list[str], *, patterns: bool = True) -> list[Analysis]:
        views = []
        for start in range(0, len(names), VIEWS_PER_TURN):
            views += [
                self.engine.view(n, patterns=patterns)
                for n in names[start : start + VIEWS_PER_TURN]
            ]
            await asyncio.sleep(0)
        return views

    async def updates(self, wanted: Collection[str] | None = None) -> AsyncGenerator[Update, None]:
        """A snapshot first, then what changed, until ``switch(False)``."""
        listener = _Listener(wanted)
        if listener.wanted is None:
            self._to_all.add(listener)
        else:
            for name in listener.wanted:
                self._to.setdefault(name, set()).add(listener)
        wanted = listener.wanted
        try:
            names = [n for n in self.engine.instruments() if wanted is None or n in wanted]
            recent = self.engine.events(limit=50)
            seen = recent[-1].seq if recent else 0
            yield Update(
                analyses=await self.views(names),
                events=[e for e in recent if wanted is None or e.instrument in wanted],
            )
            while True:
                await listener.wake.wait()
                if not listener.closed:
                    await asyncio.sleep(self._interval)  # gather a burst into one message
                if listener.closed:  # looked at last: the switch wakes nobody who sleeps here
                    return
                listener.wake.clear()
                changed, listener.changed = listener.changed, set()
                new = self.engine.events(after=seen, limit=500)
                seen = new[-1].seq if new else seen
                yield Update(
                    analyses=await self.views(sorted(changed)),
                    events=[e for e in new if wanted is None or e.instrument in wanted],
                )
        finally:
            self._to_all.discard(listener)
            for name in listener.wanted or ():
                if listening := self._to.get(name):
                    listening.discard(listener)
                    if not listening:
                        del self._to[name]
