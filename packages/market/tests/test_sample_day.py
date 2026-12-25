"""The recorded sample day of ``harness.sample`` through this package's own reader and feed.

``sample_day_bars.txt`` has every bar of that day: the one-minute bars as they closed and were
corrected, sorted by time and stock, then the 5m, 15m, 1h and 1d bars. ``reference_bars.py``
writes it from the ticks without this package. After a change to the sample day, run it again.
"""

from datetime import timedelta
from pathlib import Path

import pytest
from harness.sample import DAY, RECORDED_DAY, SampleMarket, Trade, recorded_day
from harness.sample.day import to_lines
from harness_market import (
    BarEvent,
    Flag,
    InstrumentId,
    LiveHub,
    MarketCalendar,
    MarketFeed,
    Quality,
    Quote,
)
from harness_market.bars import daily_bars, resample
from harness_market.providers import ReplaySource
from market_support import line
from reference_bars import EXPECTED_BARS, reference_bars


class Seen(LiveHub):
    def __init__(self) -> None:
        super().__init__()
        self.quotes: list[Quote] = []
        self.bars: list[BarEvent] = []

    def publish_quote(self, quote: Quote) -> None:
        super().publish_quote(quote)
        self.quotes.append(quote)

    def publish_bar(self, event: BarEvent) -> None:
        super().publish_bar(event)
        self.bars.append(event)


async def play(path: Path) -> tuple[MarketFeed, list[Quote]]:
    feed, hub = await replay(path)
    return feed, hub.quotes


async def replay(path: Path) -> tuple[MarketFeed, Seen]:
    source, hub = ReplaySource(path), Seen()
    assert source.synthetic
    feed = MarketFeed(source, sorted({t.instrument for t in source.ticks}), hub=hub)
    await feed.run(reconnect=False)
    return feed, hub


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


async def test_the_day_gives_the_expected_bars_corrections_and_flags() -> None:
    feed, hub = await replay(RECORDED_DAY)
    # The sort is stable, so a correction stays behind the bar it corrects.
    events = sorted(hub.bars, key=lambda e: (e.bar.start, e.bar.instrument))
    minutes = [b for who in feed.instruments for b in feed.builder.current(who)]
    calendar = MarketCalendar()
    larger = [b for size in (5, 15, 60) for b in resample(minutes, size, calendar)]
    out = [line(e.kind, e.bar, e.previous) for e in events]
    out += [line("bar", b) for b in larger + daily_bars(minutes)]
    assert "".join(out).encode() == EXPECTED_BARS.read_bytes()


def test_the_reference_builder_writes_the_expected_bars() -> None:
    assert reference_bars().encode() == EXPECTED_BARS.read_bytes()


def test_the_expected_bars_around_the_planted_faults() -> None:
    """Added up by hand from the ticks, so that a new file can't quietly change them."""
    lines = EXPECTED_BARS.read_text(encoding="utf-8").splitlines()
    minutes = [row for row in lines if row.split()[1] == "1m"]
    starts = {(row.split()[3], row.split()[2].removeprefix("NSE:")) for row in minutes}
    # Nothing for 10 minutes: a minute without trades has no bar.
    gap = [f"10:{minute}" for minute in range(29, 41) if (f"10:{minute}", "AUSHVERA") in starts]
    assert gap == ["10:29", "10:40"]
    # The same for every stock.
    assert not {"11:20", "11:21"} & {start for start, _ in starts}
    assert [sum(start == at for start, _ in starts) for at in ("11:19", "11:22")] == [8, 8]
    # The 646 shares that came twice count once: 646+1197+871+325+361+1022+1223.
    assert (
        "closed     1m NSE:CHAKRAVO 12:00 1372.05 1372.2 1372.05 1372.05 v5645 r0 synthetic"
        in minutes
    )
    # 124 shares at 225.10, traded first and heard 90 seconds later, make a new open.
    was = "224.95 225.15 224.95 224.95 v1043 r0 synthetic"
    now = "225.1 225.15 224.95 224.95 v1167 r1 corrected,late,synthetic"
    head = "1m NSE:LOHTARA 12:30"
    late = f"correction {head} {now} was {was}"
    assert [row for row in minutes if "corrected" in row] == [late]
    assert minutes.index(f"closed     {head} {was}") < minutes.index(late)
    # A wrong price and a wrong time are kept and marked.
    assert [row.split(" 1m ")[1] for row in minutes if "suspect" in row] == [
        "NSE:SETUVANTA 13:30 1162.1 1162.1 929.7 929.75 v20387 r0 suspect,synthetic",
        "NSE:SWADORA 14:00 95 95 94.9 94.9 v13654 r0 suspect,synthetic",
    ]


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
