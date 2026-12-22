"""Phase 2 exit test: a recorded day with gaps, duplicates and late ticks."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from harness_market import BarBuilder, BarStore, Flag, MarketFeed, Tick, TickGate, TimeBar
from harness_market.providers import ReplaySource, record
from harness_market.quality import Rejected, missing_bars
from market_support import DAY, INFY, TCS, at, tick

RECORDED = [
    tick("09:05:00", 99, seq=1),  # pre-open: a quote, no bar
    tick("09:15:01", 100, 10, seq=2),
    tick("09:15:40", 102, 5, seq=3),
    tick("09:15:20", 98, 5, seq=4),  # out of order, still in time
    tick("09:15:40", 102, 5, seq=3),  # duplicate
    tick("09:16:05", 101, 7, seq=5),
    # nothing at 09:17
    tick("09:18:00", 103, 1, seq=6),
    tick("09:15:59", 105, 2, seq=7),  # late: the 09:15 bar is closed
    tick("08:00:00", 90, seq=8),  # before the market opens
    tick("09:18:10", 0, seq=9),  # impossible price
]


def prices(bar: TimeBar) -> tuple[int, int, int, int, int]:
    return (int(bar.open), int(bar.high), int(bar.low), int(bar.close), bar.volume)


async def run(folder: Path, name: str) -> tuple[MarketFeed, BarStore]:
    path = folder / f"{name}.jsonl"
    record(path, RECORDED)
    store = BarStore(folder / name, synthetic=False)
    feed = MarketFeed(ReplaySource(path), [INFY], store=store)
    await feed.run(reconnect=False)
    return feed, store


async def test_replayed_day_gives_the_expected_bars_and_flags(tmp_path: Path) -> None:
    feed, store = await run(tmp_path, "first")

    bars = store.read("1m", [INFY])
    assert [(b.start, prices(b), b.revision) for b in bars] == [
        (at("09:15:00"), (100, 105, 98, 105, 22), 1),
        (at("09:16:00"), (101, 101, 101, 101, 7), 0),
        (at("09:18:00"), (103, 103, 103, 103, 1), 0),
    ]
    assert bars[0].flags == {Flag.CORRECTED, Flag.LATE}
    assert bars[1].flags == frozenset()
    assert feed.counts["rejected_duplicate"] == 1
    assert feed.counts["rejected_outside_session"] == 1
    assert feed.counts["rejected_bad_price"] == 1
    assert feed.counts["bars_correction"] == 1
    session = feed.gate.session(INFY, DAY)
    assert session
    assert at("09:17:00") in missing_bars(bars, session, timedelta(minutes=1), at("09:19:00"))
    # The late tick is older than the newest price, so it must not move the quote back.
    assert feed.hub.latest[INFY].price == Decimal(103)

    _, again = await run(tmp_path, "second")
    assert again.version("1m") == store.version("1m")


def test_quiet_stocks_close_when_exchange_time_moves_on() -> None:
    gate, builder = TickGate(), BarBuilder()
    first = tick("09:15:01", 100)
    accepted = gate.check(first)
    assert not isinstance(accepted, Rejected)
    assert builder.add(first, accepted) == []
    assert builder.advance(at("09:16:01")) == []  # still inside the two seconds for late ticks
    (event,) = builder.advance(at("09:16:02"))
    assert (event.kind, event.bar.close) == ("closed", Decimal(100))


def test_closing_auction_gets_its_own_bar_and_the_last_minute_keeps_1530() -> None:
    gate, builder = TickGate(closing_auction=[INFY]), BarBuilder()
    events = []
    for t in (tick("15:14:30", 100), tick("15:32:00", 104), tick("15:30:00", 50, instrument=TCS)):
        verdict = gate.check(t)
        assert not isinstance(verdict, Rejected)
        events += builder.add(t, verdict)
    bars = {(b.instrument, b.start): b for b in [e.bar for e in events + builder.flush()]}
    assert bars[INFY, at("15:15:00")].flags == {Flag.AUCTION}
    assert bars[TCS, at("15:29:00")].close == Decimal(50)


def test_bars_over_a_feed_gap_are_flagged() -> None:
    gate, builder = TickGate(), BarBuilder()
    t = tick("09:20:30", 100)
    verdict = gate.check(t)
    assert not isinstance(verdict, Rejected)
    builder.add(t, verdict)
    builder.mark_gap(at("09:20:40"), at("09:22:00"))
    assert Flag.GAP in builder.flush()[0].bar.flags


def test_gate_fails_closed() -> None:
    gate = TickGate()
    assert gate.check(tick("10:00:00", 100, delay=-60)) is Rejected.FUTURE
    assert gate.check(tick("10:00:00", 100, day=date(2027, 1, 4))) is Rejected.NO_CALENDAR
    assert gate.check(tick("10:00:00", 100, day=date(2026, 12, 25))) is Rejected.OUTSIDE_SESSION
    assert not isinstance(gate.check(tick("10:00:00", 100)), Rejected)
    assert gate.check(tick("10:00:00", 100, day=date(2026, 12, 18))) is Rejected.OLD_DAY
    # Without a sequence number, only an identical tick is a repeat.
    assert gate.check(tick("10:00:00", 100)) is Rejected.DUPLICATE
    assert not isinstance(gate.check(tick("10:00:00", 101)), Rejected)


def test_a_far_price_is_flagged_not_dropped() -> None:
    gate = TickGate()
    gate.prev_close[INFY] = Decimal(100)
    verdict = gate.check(tick("10:00:00", 50))
    assert not isinstance(verdict, Rejected) and Flag.PRICE_JUMP in verdict.flags


def test_a_restart_never_replaces_a_whole_bar_with_part_of_one(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)

    def feed_with(*ticks: Tick) -> None:
        gate, builder = TickGate(), BarBuilder()
        events = []
        for t in ticks:
            verdict = gate.check(t)
            assert not isinstance(verdict, Rejected)
            events += builder.add(t, verdict)
        store.write([e.bar for e in events + builder.flush()])

    feed_with(tick("10:00:01", 100, 50), tick("10:00:50", 110, 50))
    # The next run sees a newer minute first, then a late tick for the saved one.
    feed_with(tick("10:05:00", 120), tick("10:00:59", 1, 1))
    assert prices(store.read("1m", [INFY])[0]) == (100, 110, 100, 110, 100)


def test_compacting_keeps_the_same_bars(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)
    for minute in ("10:00:00", "10:01:00", "10:01:00"):
        one = Decimal(1)
        store.write([TimeBar(INFY, "1m", at(minute), one, one, one, one, 1, "test")])
    before = store.version("1m")
    store.compact("1m", DAY)
    assert len(list((tmp_path / "real" / "raw" / "1m" / "2026-12-21").glob("*.parquet"))) == 1
    assert store.version("1m") == before and len(store.read("1m")) == 2


def test_yesterdays_bars_are_not_part_of_today() -> None:
    gate, builder = TickGate(), BarBuilder()
    for t in (tick("15:29:00", 100, day=date(2026, 12, 18)), tick("09:15:00", 101)):
        verdict = gate.check(t)
        assert not isinstance(verdict, Rejected)
        builder.add(t, verdict)
    assert [b.start for b in builder.current(INFY)] == [at("09:15:00")]
