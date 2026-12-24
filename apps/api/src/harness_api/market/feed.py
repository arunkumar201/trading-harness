"""Which price feed runs. There is no live provider yet, so only sample prices have one."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime, timedelta

import structlog
from harness.market import SyntheticProvider, listings
from harness.tools import ToolError
from harness_market import (
    BarBuilder,
    InstrumentId,
    LiveHub,
    MarketCalendar,
    MarketFeed,
    Phase,
    Quality,
)
from harness_market.providers import SampleSource, practice_clock
from harness_market.session import IST, CalendarGap

log = structlog.get_logger("harness_api.market.feed")


_HOURS_SECONDS = 5.0


def sample_feed(
    provider: SyntheticProvider, ticks_per_second: float, hub: LiveHub | None = None
) -> MarketFeed | None:
    """Takes a moment, because it reads the last closes. Call it in a thread."""
    try:
        clock = practice_clock()
        source = SampleSource(provider, ticks_per_second=ticks_per_second, clock=clock)
        feed = MarketFeed(
            source,
            [InstrumentId.of(i.symbol) for i in listings(provider)],
            hub=hub,
            clock=clock,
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


class SampleSessions:
    """The sample feed of an app without a market process. A new one takes over at each session end.

    Readers keep this object and its hub, so they go on hearing the new one.
    """

    def __init__(
        self, provider: SyntheticProvider, ticks_per_second: float, first: MarketFeed
    ) -> None:
        self._provider = provider
        self._ticks_per_second = ticks_per_second
        self._feed = first
        self.hub = first.hub

    @property
    def builder(self) -> BarBuilder:
        return self._feed.builder

    def clock(self) -> datetime:
        return self._feed.clock()

    def quality(self, name: InstrumentId) -> Quality:
        return self._feed.quality(name)

    async def run(self) -> None:
        while True:
            feeding = asyncio.create_task(self._feed.run())
            try:
                while True:
                    done, _ = await asyncio.wait({feeding}, timeout=_HOURS_SECONDS)
                    if done:
                        return feeding.result()
                    if sample_feed_over(self._feed.clock(), datetime.now(UTC)):
                        break
            finally:
                feeding.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await feeding
            log.info("sample_session_over")
            # A practice session can be earlier than the last one, and older prices are refused.
            self.hub.latest.clear()
            following = await asyncio.to_thread(
                sample_feed, self._provider, self._ticks_per_second, self.hub
            )
            if following is None:
                return
            self._feed = following
