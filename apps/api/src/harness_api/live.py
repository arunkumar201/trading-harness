"""Finds the live prices, and connects them to the analysis and the price endpoints that read them.

With Redis, the prices come from the market process. Without it, as in ``scripts/dev.sh``, the API
runs the sample feed itself. With real history there is no live provider yet, so the analysis
covers the last finished day and the price endpoints answer that there is no feed.
Made-up prices are never put on top of real ones.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

import structlog
from harness.market import MarketDataProvider, SyntheticProvider
from harness.tools import ToolError
from harness_analysis import AnalysisService, LiveAnalysisEngine, MarketQuotes
from harness_market.providers import practice_clock

from harness_api.market.channel import QuoteReader, connect
from harness_api.market.feed import SampleSessions, sample_feed
from harness_api.quotes import LivePrices

log = structlog.get_logger("harness_api.live")


Feed = SampleSessions | QuoteReader
"""The one source of prices. Both have a ``hub`` to listen to and the ``clock`` of the feed."""


async def live_prices(
    provider: MarketDataProvider, sample_ticks_per_second: float, redis_url: str | None = None
) -> Feed | None:
    """The app's one source of live prices, or None. ``build_analysis`` returns the work that
    runs it."""
    if not isinstance(provider, SyntheticProvider) or sample_ticks_per_second <= 0:
        return None
    if redis_url is None:
        feed = await asyncio.to_thread(sample_feed, provider, sample_ticks_per_second)
        return SampleSessions(provider, sample_ticks_per_second, feed) if feed else None
    return _reader(redis_url)


async def build_analysis(
    provider: MarketDataProvider, prices: Feed | None
) -> tuple[AnalysisService, LivePrices | None, Coroutine[Any, Any, None] | None]:
    """The service, the price endpoints' view of the feed, and the work to run in the background.

    With live prices, every stock's history is loaded here, before the app takes requests, so that
    loading never competes with them.
    """
    if prices is None:
        return AnalysisService(provider, LiveAnalysisEngine()), None, None
    service = AnalysisService(provider, LiveAnalysisEngine(), clock=prices.clock)
    await asyncio.to_thread(service.watch_all)
    return service, LivePrices(prices, provider), _run(service, prices)


def _reader(redis_url: str) -> QuoteReader | None:
    try:
        return QuoteReader(connect(redis_url), practice_clock())
    except ToolError as error:  # no holiday list for this year
        log.warning("live_feed_off", reason=str(error))
        return None


async def _run(service: AnalysisService, prices: Feed) -> None:
    try:
        quotes = MarketQuotes(prices)  # listen before the first price
        await asyncio.gather(prices.run(), service.run(quotes))
    except Exception:
        log.exception("live_analysis_failed")
