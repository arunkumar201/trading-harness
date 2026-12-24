"""Which price feed runs. There is no live provider yet, so only sample prices have one."""

from __future__ import annotations

from datetime import timedelta

import structlog
from harness.market import SyntheticProvider, listings
from harness.tools import ToolError
from harness_market import InstrumentId, MarketFeed
from harness_market.providers import SampleSource, practice_clock

log = structlog.get_logger("harness_api.market.feed")


def sample_feed(provider: SyntheticProvider, ticks_per_second: float) -> MarketFeed | None:
    """Takes a moment, because it reads the last closes. Call it in a thread."""
    try:
        clock = practice_clock()
        source = SampleSource(provider, ticks_per_second=ticks_per_second, clock=clock)
        feed = MarketFeed(
            source, [InstrumentId.of(i.symbol) for i in listings(provider)], clock=clock
        )
        day = provider.last_session()
        feed.load_previous_closes(source.daily(feed.instruments, day - timedelta(days=10), day))
    except ToolError as error:  # no holiday list for this year
        log.warning("live_feed_off", reason=str(error))
        return None
    return feed
