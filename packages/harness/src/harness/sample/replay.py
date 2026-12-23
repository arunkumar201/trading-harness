"""Plays trades back as quotes, in the order they were received and with their original times."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence

from harness.domain import InstrumentId, Quote
from harness.sample.trades import PROVIDER, Trade, received


class ReplayQuotes:
    """A ``QuoteSource``. ``speed`` 1 plays at the speed the trades arrived, 10 plays ten times
    as fast, and None doesn't wait at all."""

    name = PROVIDER
    synthetic = True

    def __init__(self, trades: Sequence[Trade], *, speed: float | None = None) -> None:
        if speed is not None and speed <= 0:
            raise ValueError("speed must be above 0, or None for as fast as possible")
        self.trades = sorted(trades, key=received)
        self.speed = speed

    async def stream(self, instruments: Sequence[InstrumentId], /) -> AsyncIterator[Quote]:
        wanted = set(instruments)
        quotes = [t.quote for t in self.trades if t.quote.instrument_id in wanted]
        loop = asyncio.get_running_loop()
        began = loop.time()
        for n, quote in enumerate(quotes):
            if self.speed is not None:
                played = (quote.received_ts - quotes[0].received_ts).total_seconds() / self.speed
                # Counted from the start, so that slow readers and short sleeps add no drift.
                await asyncio.sleep(max(0.0, began + played - loop.time()))
            elif n % 500 == 0:
                await asyncio.sleep(0)  # let others run
            yield quote
