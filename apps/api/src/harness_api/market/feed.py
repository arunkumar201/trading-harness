"""Which price feed runs. There is no live provider yet, so only sample prices have one."""

from __future__ import annotations

from datetime import datetime, timedelta

import structlog
from harness.market import SyntheticProvider, listings
from harness.tools import ToolError
from harness_market import InstrumentId, MarketCalendar, MarketFeed, Phase
from harness_market.providers import SampleSource, practice_clock
from harness_market.session import IST, CalendarGap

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


def sample_feed_over(feed_time: datetime, now: datetime) -> bool:
    """Whether a new sample feed has to take over from one whose clock shows ``feed_time``.

    Its clock runs on from where it started, so without this a practice session would end after a
    few hours, and one that began before the market opened would never become the real day.
    """

    def open_at(moment: datetime) -> bool:
        session = MarketCalendar().session(moment.astimezone(IST).date())
        return session is not None and session.phase(moment) is Phase.CONTINUOUS

    try:
        practising = abs(feed_time - now) > timedelta(minutes=1)
        return not open_at(feed_time) or (practising and open_at(now))
    except CalendarGap:
        return False
