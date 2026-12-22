"""Starts the price feed and the real-time analysis that reads it.

With made-up data there is a sample feed, so live figures move with no keys. With real history
there is no live provider yet, so the analysis covers the last finished day. Made-up prices are
never put on top of real ones.

There is one ``MarketFeed`` for the whole app: anything else that needs live prices should use it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from datetime import timedelta
from typing import Any

import structlog
from harness.market import MarketDataProvider, SyntheticProvider
from harness.tools import ToolError
from harness_analysis import AnalysisService, LiveAnalysisEngine, MarketQuotes
from harness_market import MarketFeed
from harness_market.providers import SampleSource, practice_clock

log = structlog.get_logger("harness_api.live")


async def build_analysis(
    provider: MarketDataProvider, sample_ticks_per_second: float
) -> tuple[AnalysisService, Coroutine[Any, Any, None] | None]:
    """The service, and the work to run in the background if there is a live feed.

    With a feed, every stock's history is loaded here, before the app takes requests, so that
    loading never competes with them.
    """
    feed = None
    if isinstance(provider, SyntheticProvider) and sample_ticks_per_second > 0:
        try:
            clock = practice_clock()
        except ToolError as error:  # no holiday list for this year
            log.warning("live_feed_off", reason=str(error))
        else:
            source = SampleSource(provider, ticks_per_second=sample_ticks_per_second, clock=clock)
            feed = MarketFeed(source, source.instruments(), clock=clock)
    if feed is None:
        return AnalysisService(provider, LiveAnalysisEngine()), None
    service = AnalysisService(provider, LiveAnalysisEngine(), clock=feed.clock)
    await asyncio.to_thread(_prepare, service, feed)
    return service, _run(service, feed)


def _prepare(service: AnalysisService, feed: MarketFeed) -> None:
    service.watch_all()
    source = feed.source
    assert isinstance(source, SampleSource)  # noqa: S101 - built just above
    day = source.provider.last_session()
    feed.load_previous_closes(source.daily(feed.instruments, day - timedelta(days=10), day))


async def _run(service: AnalysisService, feed: MarketFeed) -> None:
    try:
        quotes = MarketQuotes(feed)  # listen before the first tick
        await asyncio.gather(feed.run(), service.run(quotes))
    except Exception:
        log.exception("live_analysis_failed")
