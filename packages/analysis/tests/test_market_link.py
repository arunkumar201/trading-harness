"""Against the real market data service, with no network."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

from analysis_support import at
from harness.calendar import IST
from harness.market import SyntheticProvider
from harness_analysis import AnalysisService, LiveAnalysisEngine, MarketQuotes, usual_volume
from harness_market import InstrumentId, MarketFeed, Quality, Tick, TimeBar
from harness_market.providers import SampleSource

SYMBOL = InstrumentId.of("ZELQORA")


def tick(clock: str, price: str, seq: int) -> Tick:
    return Tick(SYMBOL, Decimal(price), 10, at(clock), at(clock), "sample", seq, synthetic=True)


async def test_feed_ticks_reach_listeners(provider: SyntheticProvider) -> None:
    feed = MarketFeed(SampleSource(provider), [SYMBOL], clock=lambda: at("10:00:00"))
    service = AnalysisService(provider, LiveAnalysisEngine(), interval=0, clock=feed.clock)
    name = await service.ensure("zelqora")
    assert name == "NSE:ZELQORA"
    running = asyncio.create_task(service.run(MarketQuotes(feed)))
    updates = service.updates([name])
    first = await anext(updates)
    assert first.analyses[0].status == "closed"

    feed.on_tick(tick("09:59:59", "100.00", 1))
    second = await asyncio.wait_for(anext(updates), 2)
    view = second.analyses[0]
    assert (view.price, view.volume_traded, view.synthetic) == (100.0, 10, True)
    assert view.status == "live" and view.session == date(2026, 12, 21)

    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    await updates.aclose()
    assert not service.feed_running and feed.hub.subscribers == 0


async def test_a_price_said_again_as_stale_stays_stale(provider: SyntheticProvider) -> None:
    feed = MarketFeed(SampleSource(provider), [SYMBOL], clock=lambda: at("10:00:00"))
    listening = MarketQuotes(feed).quotes()
    feed.on_tick(tick("09:59:59", "100.00", 1))
    good = await anext(listening)
    feed.hub.publish_quote(replace(feed.hub.latest[SYMBOL], quality=Quality.STALE, seq=2))
    old = await anext(listening)
    assert (good.quality, old.quality) == ("simulated", "stale")
    await listening.aclose()


async def test_a_doubtful_price_stays_doubtful(provider: SyntheticProvider) -> None:
    feed = MarketFeed(SampleSource(provider), [SYMBOL], clock=lambda: at("10:00:00"))
    listening = MarketQuotes(feed).quotes()
    feed.on_tick(tick("09:59:59", "100.00", 1))
    await anext(listening)
    feed.hub.publish_quote(replace(feed.hub.latest[SYMBOL], quality=Quality.SUSPECT, seq=2))
    assert (await anext(listening)).quality == "suspect"
    await listening.aclose()


async def test_today_is_built_from_the_feed_not_from_history() -> None:
    provider = SyntheticProvider(end=date(2026, 12, 21))
    morning = AnalysisService(provider, LiveAnalysisEngine(), clock=lambda: at("10:00:00"))
    name = await morning.ensure("NSE:ZELQORA")
    assert morning.engine.session_of(name) == date(2026, 12, 18)
    evening = AnalysisService(provider, LiveAnalysisEngine(), clock=lambda: at("16:00:00"))
    await evening.ensure(name)
    assert evening.engine.session_of(name) == date(2026, 12, 21)


def minute_bars(day: date, minutes: int, volume: int) -> list[TimeBar]:
    opened = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    one = Decimal(1)
    return [
        TimeBar(SYMBOL, "1m", opened + timedelta(minutes=i), one, one, one, one, volume, "sample")
        for i in range(minutes)
    ]


def test_usual_volume_needs_five_whole_days() -> None:
    days = [date(2026, 12, d) for d in (7, 8, 9, 10, 11)]
    whole = [bar for n, day in enumerate(days, 1) for bar in minute_bars(day, 375, n * 10)]
    usual = usual_volume(whole)
    assert usual is not None and len(usual) == 375
    assert usual[0] == 30 and usual[-1] == 30 * 375
    short_day = minute_bars(date(2026, 12, 14), 100, 999)
    assert usual_volume(whole + short_day) == usual  # a part day is left out
    assert usual_volume(whole[375:] + short_day) is None
