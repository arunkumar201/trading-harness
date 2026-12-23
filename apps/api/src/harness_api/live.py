"""Connects live prices to the real-time analysis and the price endpoints that read them.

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
from harness_market import MarketFeed
from harness_market.providers import practice_clock

from harness_api.market.channel import QuoteReader, connect
from harness_api.market.feed import sample_feed
from harness_api.quotes import LivePrices

log = structlog.get_logger("harness_api.live")


async def build_analysis(
    provider: MarketDataProvider, sample_ticks_per_second: float, redis_url: str | None = None
) -> tuple[AnalysisService, LivePrices | None, Coroutine[Any, Any, None] | None]:
    """The service, the live prices if there are any, and then the work to run in the background.

    With live prices, every stock's history is loaded here, before the app takes requests, so that
    loading never competes with them.
    """
    prices: MarketFeed | QuoteReader | None = None
    if isinstance(provider, SyntheticProvider) and sample_ticks_per_second > 0:
        if redis_url is None:
            prices = await asyncio.to_thread(sample_feed, provider, sample_ticks_per_second)
        else:
            prices = _reader(redis_url)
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


async def _run(service: AnalysisService, prices: MarketFeed | QuoteReader) -> None:
    try:
        quotes = MarketQuotes(prices)  # listen before the first price
        await asyncio.gather(prices.run(), service.run(quotes))
    except Exception:
        log.exception("live_analysis_failed")
