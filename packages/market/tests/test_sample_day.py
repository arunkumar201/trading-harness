"""The recorded sample day of ``harness.sample`` through this package's own reader and feed.

``sample_day_bars.txt`` has every one-minute bar of that day in the order it closed: start in IST,
stock, open, high, low, close, volume and flags. The one late trade adds a line with the bar before
it. The file was worked out from the ticks alone, without this package. Every bar is ``synthetic``,
so the file leaves that flag out and the test checks it.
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
    MarketFeed,
    Quality,
    Quote,
    TimeBar,
)
from harness_market.bars import daily_bars
from harness_market.providers import ReplaySource

EXPECTED_BARS = Path(__file__).with_name("sample_day_bars.txt")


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


def values(bar: TimeBar) -> str:
    assert Flag.SYNTHETIC in bar.flags
    prices = " ".join(f"{p.normalize():f}" for p in (bar.open, bar.high, bar.low, bar.close))
    flags = ",".join(sorted(bar.flags - {Flag.SYNTHETIC}))
    return f"{prices} {bar.volume} {flags}".rstrip()


def line(event: BarEvent) -> str:
    bar, before = event.bar, event.previous
    assert (event.kind == "correction") == (before is not None) == (bar.revision == 1)
    was = "" if before is None else f" was {values(before)}"
    return f"{bar.start:%H:%M} {bar.instrument.removeprefix('NSE:')} {values(bar)}{was}\n"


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


async def test_the_day_gives_the_expected_minute_bars_corrections_and_flags() -> None:
    _, hub = await replay(RECORDED_DAY)
    assert "".join(map(line, hub.bars)).encode() == EXPECTED_BARS.read_bytes()


def test_the_expected_bars_around_the_planted_faults() -> None:
    """Added up by hand from the ticks, so that a new file can't quietly change them."""
    lines = EXPECTED_BARS.read_text(encoding="utf-8").splitlines()
    starts = {tuple(row.split(" ", 2)[:2]) for row in lines}
    # Nothing for 10 minutes: a minute without trades has no bar.
    gap = [f"10:{minute}" for minute in range(29, 41) if (f"10:{minute}", "AUSHVERA") in starts]
    assert gap == ["10:29", "10:40"]
    # The same for every stock.
    assert not {"11:20", "11:21"} & {start for start, _ in starts}
    assert [sum(start == at for start, _ in starts) for at in ("11:19", "11:22")] == [8, 8]
    # The 646 shares that came twice count once: 646+1197+871+325+361+1022+1223.
    assert "12:00 CHAKRAVO 1372.05 1372.2 1372.05 1372.05 5645" in lines
    # 124 shares at 225.10, traded first and heard 90 seconds later, make a new open.
    before = "224.95 225.15 224.95 224.95 1043"
    late = f"12:30 LOHTARA 225.1 225.15 224.95 224.95 1167 corrected,late was {before}"
    assert [row for row in lines if "corrected" in row] == [late]
    assert lines.index(f"12:30 LOHTARA {before}") < lines.index(late)
    # A wrong price and a wrong time are kept and marked.
    assert [row for row in lines if "suspect" in row] == [
        "13:30 SETUVANTA 1162.1 1162.1 929.7 929.75 20387 suspect",
        "14:00 SWADORA 95 95 94.9 94.9 13654 suspect",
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
