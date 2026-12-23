"""One recorded day against bars made by hand, and ticks cut into batches."""

from itertools import pairwise
from pathlib import Path

from harness_market import (
    BarBuilder,
    BarEvent,
    LiveHub,
    MarketCalendar,
    MarketFeed,
    Tick,
    TickGate,
    TimeBar,
)
from harness_market.bars import daily_bars, resample
from harness_market.providers import ReplaySource
from harness_market.quality import Accepted
from hypothesis import given
from hypothesis import strategies as st
from market_support import INFY, TCS, at, tick

RECORDED = Path(__file__).parent / "recorded_day"


class Recorder(LiveHub):
    def __init__(self) -> None:
        super().__init__()
        self.events: list[BarEvent] = []

    def publish_bar(self, event: BarEvent) -> None:
        self.events.append(event)


def values(b: TimeBar) -> str:
    prices = " ".join(f"{p.normalize():f}" for p in (b.open, b.high, b.low, b.close))
    return f"{prices} v{b.volume} r{b.revision} {','.join(sorted(b.flags))}"


def line(kind: str, b: TimeBar, previous: TimeBar | None = None) -> str:
    was = "" if previous is None else f" was {values(previous)}"
    return f"{kind:10} {b.interval} {b.instrument} {b.start:%H:%M} {values(b)}{was}\n"


async def test_the_recorded_day_gives_the_expected_bytes() -> None:
    hub = Recorder()
    feed = MarketFeed(
        ReplaySource(RECORDED / "ticks.jsonl"),
        [INFY, TCS],
        gate=TickGate(closing_auction=[INFY]),
        hub=hub,
    )
    await feed.run(reconnect=False)

    minutes = feed.builder.current(INFY) + feed.builder.current(TCS)
    calendar = MarketCalendar()
    larger = [b for size in (5, 15, 60) for b in resample(minutes, size, calendar)]
    out = [line(e.kind, e.bar, e.previous) for e in hub.events]
    out += [line("bar", b) for b in larger + daily_bars(minutes)]
    assert "".join(out).encode() == (RECORDED / "expected.txt").read_bytes()
    refused = {k: n for k, n in feed.counts.items() if k.startswith("rejected_")}
    assert refused == {
        "rejected_duplicate": 1,
        "rejected_bad_price": 1,
        "rejected_outside_session": 1,
    }


def build(batches: list[list[Tick]]) -> list[BarEvent]:
    """The clock is read after each batch, at the newest exchange time seen."""
    gate, builder, events = TickGate(), BarBuilder(), []
    newest = at("09:15:00")
    for batch in batches:
        for one in batch:
            verdict = gate.check(one)
            if isinstance(verdict, Accepted):
                events += builder.add(one, verdict)
                newest = max(newest, one.exchange_ts)
        events += builder.advance(newest)
    return events + builder.flush()


# A few minutes and prices, so that late, repeated and out of order ticks are common.
ticks = st.builds(
    lambda minute, second, value, who: tick(f"09:{minute}:{second:02d}", value, instrument=who),
    st.integers(15, 20),
    st.integers(0, 59),
    st.integers(98, 102),
    st.sampled_from([INFY, TCS]),
)


@given(st.lists(ticks, max_size=30), st.data())
def test_any_split_into_batches_gives_the_same_bars(day: list[Tick], data: st.DataObject) -> None:
    cuts = sorted(data.draw(st.lists(st.integers(0, len(day)), max_size=8)))
    edges = [0, *cuts, len(day)]
    batches = [day[a:b] for a, b in pairwise(edges)]
    assert build(batches) == build([day])
