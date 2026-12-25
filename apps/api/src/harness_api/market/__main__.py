from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import structlog
from harness.market import SyntheticProvider
from harness.tools import Health
from harness_market import MarketFeed
from prometheus_client import Gauge
from redis.asyncio import Redis
from sqlalchemy.exc import SQLAlchemyError

from harness_api.db import create_engine, create_sessions
from harness_api.integrations.spec import AnySpec, IntegrationSettings
from harness_api.integrations.switches import Parts, Switches
from harness_api.market.channel import QuoteSender, connect
from harness_api.market.feed import sample_feed, sample_feed_over
from harness_api.runtime import Process, run
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.market")

FEED_AGE = Gauge("market_feed_age_seconds", "Time since the last price from the provider")
_FIRST_LOOK_SECONDS = 5.0
_HOURS_SECONDS = 5.0


class Feeds(Parts):
    """The live prices of the integrations that are on. ``work`` streams the first one."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._feeds: dict[str, MarketFeed] = {}

    def first(self) -> MarketFeed | None:
        """The one to stream. Real prices never go beside a sample history, nor the reverse."""
        return next((feed for feed in self._feeds.values() if self._fits(feed)), None)

    def _fits(self, feed: MarketFeed) -> bool:
        return feed.source.synthetic == (self._settings.market_provider == "synthetic")

    async def start(self, spec: AnySpec, settings: IntegrationSettings) -> None:
        if spec.feed is not None:
            self._feeds[spec.id] = await spec.feed(self._settings, settings)

    async def stop(self, spec: AnySpec) -> None:
        self._feeds.pop(spec.id, None)

    async def health(self, spec: AnySpec) -> tuple[Health, str]:
        feed = self._feeds.get(spec.id)
        if feed is None:
            return Health.OK, "Running."
        if not self._fits(feed):
            needed = "synthetic" if feed.source.synthetic else "bhavcopy"
            return Health.DEGRADED, f"Its prices are not used: they need MARKET_PROVIDER={needed}."
        if feed is not self.first():
            return Health.DEGRADED, "Another integration's prices are in use."
        return (Health.OK, "Prices come in.") if feed.connected else (Health.DOWN, "No prices.")


async def work(process: Process) -> None:
    settings = process.settings
    if settings.redis_url is None:
        log.info("market_idle", reason="no Redis, so the API makes its own live prices")
        process.ready()
        await process.stop.wait()
        return
    feeds = Feeds(settings)
    redis = connect(settings.redis_url.get_secret_value())
    try:
        async with _following(settings, feeds) as switches:
            while not process.stop.is_set():
                changed = switches.changed
                given = feeds.first()
                feed = given or await _sample(settings)
                if feed is None:
                    log.info("market_idle", reason="no live provider for these settings")
                    process.ready()
                    await _first_of(process.stop, changed)
                else:
                    over = asyncio.Event()
                    watching = asyncio.create_task(_watch_hours(feed, over)) if not given else None
                    try:
                        await stream_prices(process, feed, redis, until=(changed, over))
                    finally:
                        if watching is not None:
                            watching.cancel()
    finally:
        await redis.aclose()


async def _sample(settings: Settings) -> MarketFeed | None:
    if settings.market_provider != "synthetic" or settings.live_sample_ticks_per_second == 0:
        return None
    return await asyncio.to_thread(
        sample_feed, SyntheticProvider(), settings.live_sample_ticks_per_second
    )


@asynccontextmanager
async def _following(settings: Settings, feeds: Feeds) -> AsyncIterator[Switches]:
    engine = create_engine(settings.database_url.get_secret_value(), 2)
    switches = Switches("market", create_sessions(engine), settings, feeds)
    with contextlib.suppress(SQLAlchemyError, OSError, TimeoutError):
        # So that it starts with the right prices. If the database is away, those come later.
        async with asyncio.timeout(_FIRST_LOOK_SECONDS):
            await switches.apply()
    task = asyncio.create_task(switches.run(engine))
    try:
        yield switches
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await engine.dispose()


async def _watch_hours(feed: MarketFeed, over: asyncio.Event) -> None:
    """Sets ``over`` when a new sample feed has to start: the market has opened, or the session that
    this one is in has ended. The new one starts a practice session, if the market is shut."""
    while not sample_feed_over(feed.clock(), datetime.now(UTC)):  # noqa: ASYNC110 - a look at the time
        await asyncio.sleep(_HOURS_SECONDS)
    log.info("sample_session_over")
    over.set()


async def _first_of(*events: asyncio.Event) -> None:
    waiting = [asyncio.create_task(event.wait()) for event in events]
    try:
        await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in waiting:
            task.cancel()


async def stream_prices(
    process: Process, feed: MarketFeed, redis: Redis, *, until: Iterable[asyncio.Event] = ()
) -> None:
    """Until asked to stop, or one of ``until`` is set. Ready while prices come in and go out.

    Closed bars and feed events are on ``feed.hub`` too. To put them on the event bus (issue #40),
    start one more task here that reads its own ``feed.hub.subscribe()``.
    """
    sender = QuoteSender(feed.hub, redis, feed.clock, feed.is_stale, feed.source.synthetic)
    started = feed.clock()
    FEED_AGE.set_function(lambda: (feed.clock() - (feed.last_received or started)).total_seconds())

    async def ready() -> bool:
        return feed.connected and sender.connected

    process.ready(ready)
    async with asyncio.TaskGroup() as tasks:
        running = [tasks.create_task(feed.run()), tasks.create_task(sender.run())]
        await _first_of(process.stop, *until)
        for task in running:
            task.cancel()


if __name__ == "__main__":
    settings = Settings()
    run("market", work, settings, settings.market_port)
