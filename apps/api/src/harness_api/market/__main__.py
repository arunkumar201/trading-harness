from __future__ import annotations

import asyncio

import structlog
from harness.market import SyntheticProvider
from harness_market import MarketFeed
from prometheus_client import Gauge
from redis.asyncio import Redis

from harness_api.market.channel import QuoteSender, connect
from harness_api.market.feed import sample_feed
from harness_api.runtime import Process, run
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.market")

FEED_AGE = Gauge("market_feed_age_seconds", "Time since the last price from the provider")


async def work(process: Process) -> None:
    settings = process.settings
    feed = None
    if settings.redis_url is None:
        reason = "no Redis, so the API makes its own live prices"
    elif settings.market_provider != "synthetic" or settings.live_sample_ticks_per_second == 0:
        reason = "no live provider for these settings"
    else:
        reason = "no sample feed"
        feed = await asyncio.to_thread(
            sample_feed, SyntheticProvider(), settings.live_sample_ticks_per_second
        )
    if feed is None or settings.redis_url is None:
        log.info("market_idle", reason=reason)
        process.ready()
        await process.stop.wait()
        return
    redis = connect(settings.redis_url.get_secret_value())
    try:
        await stream_prices(process, feed, redis)
    finally:
        await redis.aclose()


async def stream_prices(process: Process, feed: MarketFeed, redis: Redis) -> None:
    """Until asked to stop. Ready while prices come in and go out.

    Closed bars and feed events are on ``feed.hub`` too. To put them on the event bus (issue #40),
    start one more task here that reads its own ``feed.hub.subscribe()``.
    """
    sender = QuoteSender(feed.hub, redis, feed.clock, feed.is_stale)
    started = feed.clock()
    FEED_AGE.set_function(lambda: (feed.clock() - (feed.last_received or started)).total_seconds())

    async def ready() -> bool:
        return feed.connected and sender.connected

    process.ready(ready)
    async with asyncio.TaskGroup() as tasks:
        running = [tasks.create_task(feed.run()), tasks.create_task(sender.run())]
        await process.stop.wait()
        for task in running:
            task.cancel()


if __name__ == "__main__":
    settings = Settings()
    run("market", work, settings, settings.market_port)
