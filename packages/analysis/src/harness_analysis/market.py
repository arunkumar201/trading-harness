"""Takes live prices from the market data service (``harness_market``).

One ``MarketFeed`` serves the whole app. This only listens to its stream, so there is no second
connection to a provider and no second set of price checks.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import date, time
from typing import Protocol

from harness.calendar import IST
from harness_market import Flag, LiveHub, Quote, TimeBar
from harness_market import Quality as FeedQuality

from harness_analysis.engine import SESSION_MINUTES
from harness_analysis.types import LiveQuote, Quality

PROFILE_DAYS = 5


def to_live_quote(quote: Quote, sequence: int) -> LiveQuote:
    quality = Quality.SIMULATED if Flag.SYNTHETIC in quote.flags else Quality.OK
    if quote.quality is FeedQuality.STALE:  # the feed lost its connection: not a price of now
        quality = Quality.STALE
    elif quote.quality is FeedQuality.SUSPECT:  # the engine leaves it out
        quality = Quality.SUSPECT
    return LiveQuote(
        instrument=str(quote.instrument),
        last=float(quote.price),
        ts=quote.exchange_ts,
        sequence=sequence,
        day_volume=quote.day_volume,
        quality=quality,
        price_jump=Flag.PRICE_JUMP in quote.flags,
    )


class HasHub(Protocol):
    """A ``MarketFeed`` in this process, or a reader of the one in the market process."""

    hub: LiveHub


class MarketQuotes:
    """A :class:`~harness_analysis.service.QuoteFeed` over live prices."""

    def __init__(self, feed: HasHub) -> None:
        # Listen from now, so nothing published before ``quotes`` is first read is missed.
        self._listening = feed.hub.subscribe()

    async def quotes(self) -> AsyncIterator[LiveQuote]:
        try:
            while True:
                _, sequence, quotes, _ = await self._listening.take()
                for quote in quotes:
                    yield to_live_quote(quote, sequence)
        finally:
            self._listening.close()


def usual_volume(bars: Sequence[TimeBar]) -> list[float] | None:
    """Shares usually traded by the end of each minute, from one-minute bars of past days.

    Uses the last five days that were recorded from the open to the close. None if there are
    fewer, because a comparison with a short day would make today look busy.
    """
    days: dict[date, list[TimeBar]] = {}
    for bar in bars:
        days.setdefault(bar.start.astimezone(IST).date(), []).append(bar)
    full = []
    for day in sorted(days):
        minutes = [0] * SESSION_MINUTES
        for bar in days[day]:
            local = bar.start.astimezone(IST)
            minute = (local.hour - 9) * 60 + local.minute - 15
            if 0 <= minute < SESSION_MINUTES:
                minutes[minute] += bar.volume
        times = [bar.start.astimezone(IST).time() for bar in days[day]]
        if min(times) < time(9, 20) and max(times) >= time(15, 25):
            full.append(minutes)
    if len(full) < PROFILE_DAYS:
        return None
    usual, total = [], 0.0
    for across_days in zip(*full[-PROFILE_DAYS:], strict=True):
        total += sum(across_days) / PROFILE_DAYS
        usual.append(total)
    return usual
