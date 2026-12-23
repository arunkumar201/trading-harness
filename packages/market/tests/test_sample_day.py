"""The recorded sample day of ``harness.sample`` through this package's own reader and feed."""

from datetime import timedelta
from pathlib import Path

import pytest
from harness.sample import DAY, RECORDED_DAY, SampleMarket, Trade, recorded_day
from harness.sample.day import to_lines
from harness_market import Flag, InstrumentId, LiveHub, MarketFeed, Quality, Quote
from harness_market.bars import daily_bars
from harness_market.providers import ReplaySource


class Seen(LiveHub):
    def __init__(self) -> None:
        super().__init__()
        self.quotes: list[Quote] = []

    def publish_quote(self, quote: Quote) -> None:
        super().publish_quote(quote)
        self.quotes.append(quote)


async def play(path: Path) -> tuple[MarketFeed, list[Quote]]:
    source, hub = ReplaySource(path), Seen()
    assert source.synthetic
    feed = MarketFeed(source, sorted({t.instrument for t in source.ticks}), hub=hub)
    await feed.run(reconnect=False)
    return feed, hub.quotes


@pytest.fixture
def clean_day(tmp_path: Path) -> tuple[Path, list[Trade]]:
    trades, _ = recorded_day(faults=False)
    path = tmp_path / "clean.jsonl"
    path.write_bytes(to_lines(trades))
    return path, trades


async def test_the_feed_notices_the_planted_faults() -> None:
    feed, quotes = await play(RECORDED_DAY)
    faults = {f.kind: f for f in recorded_day()[1]}
    odd = {(q.instrument, q.exchange_ts) for q in quotes if q.quality is Quality.SUSPECT}
    wrong = (faults["price_spike"], faults["future_time"])
    assert odd == {(f.instrument_id, f.start) for f in wrong}
    assert feed.counts["rejected_duplicate"] == 1
    assert feed.counts["bars_correction"] == 1  # the late trade
    assert {k for k in feed.counts if k.startswith("rejected_")} == {"rejected_duplicate"}

    quiet = faults["gap"].instrument_id
    assert quiet is not None
    starts = {b.start for b in feed.builder.current(quiet)}
    minutes = {faults["gap"].start + timedelta(minutes=n) for n in range(10)}
    assert not minutes & starts


async def test_the_undamaged_day_raises_nothing(clean_day: tuple[Path, list[Trade]]) -> None:
    path, trades = clean_day
    feed, quotes = await play(path)
    assert feed.counts["accepted"] == len(quotes) == len(trades)
    assert {q.quality for q in quotes} == {Quality.SIMULATED}
    assert not [k for k in feed.counts if k.startswith(("rejected_", "suspect_"))]
    assert feed.counts["bars_correction"] == 0


async def test_the_undamaged_day_builds_the_daily_bars_of_the_sample_market(
    clean_day: tuple[Path, list[Trade]],
) -> None:
    feed, _ = await play(clean_day[0])
    names = [InstrumentId(i) for i in feed.instruments]
    expected = {b.instrument_id: b for b in SampleMarket(end=DAY).daily(names, DAY, DAY)}
    built = daily_bars([b for name in names for b in feed.builder.current(name)])
    assert {b.instrument for b in built} == set(expected)
    for bar in built:
        day = expected[bar.instrument]
        assert (bar.open, bar.high, bar.low, bar.close) == (day.open, day.high, day.low, day.close)
        assert bar.volume == day.volume
        assert Flag.SYNTHETIC in bar.flags
