"""Price quality over the whole recorded sample day, looked at once a second as a trader would."""

from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from harness.sample import DAY, SampleMarket, Trade, recorded_day
from harness_market import (
    InstrumentId,
    InstrumentMaster,
    InstrumentVersion,
    MarketFeed,
    Quality,
    Tick,
    TickGate,
)
from harness_market.providers import ReplaySource
from harness_market.session import IST

SECOND = timedelta(seconds=1)


@dataclass
class Watched:
    feed: MarketFeed
    seen: dict[Quality, dict[InstrumentId, list[datetime]]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(list))
    )
    """For each odd state and stock, the seconds at which it showed."""


def master(names: list[InstrumentId]) -> InstrumentMaster:
    rules = SampleMarket(end=DAY).rules()
    return InstrumentMaster(
        [
            InstrumentVersion(
                instrument_uid=name,
                exchange="NSE",
                symbol=name.symbol,
                name=name.symbol,
                isin="",
                series="EQ",
                sector=None,
                tick_size=Decimal("0.05"),
                lot_size=1,
                circuit_band_pct=Decimal(str(rules[name.symbol].circuit_band_pct)),
                closing_auction=False,
                valid_from=date(2020, 1, 1),
                valid_to=None,
                source="sample",
            )
            for name in names
        ]
    )


def watch(trades: list[Trade]) -> Watched:
    names = sorted({InstrumentId(t.quote.instrument_id) for t in trades})
    now = datetime.combine(DAY, time(9, 15), IST)
    gate = TickGate(instruments=master(names))
    ticks = [
        Tick(
            instrument=InstrumentId(t.quote.instrument_id),
            price=t.quote.last,
            quantity=t.quantity,
            exchange_ts=t.quote.exchange_ts,
            received_ts=t.quote.received_ts,
            source=t.quote.provider,
            seq=t.quote.sequence,
            synthetic=True,
        )
        for t in trades
    ]
    feed = MarketFeed(ReplaySource(ticks), names, gate=gate, clock=lambda: now)
    for bar in SampleMarket(end=DAY).daily(names, DAY - timedelta(days=7), DAY - timedelta(days=1)):
        gate.prev_close[InstrumentId(bar.instrument_id)] = bar.close  # the newest day comes last
    assert set(gate.prev_close) == set(names)
    out = Watched(feed)
    waiting = deque(ticks)
    while now < datetime.combine(DAY, time(15, 30), IST):
        now += SECOND
        while waiting and waiting[0].received_ts <= now:
            feed.on_tick(waiting.popleft())
        feed.watch_health()
        for name in feed.hub.latest:
            if (state := feed.quality(name)) is not Quality.SIMULATED:
                out.seen[state][name].append(now)
    assert not waiting
    return out


def test_a_normal_day_has_no_false_flag() -> None:
    trades, _ = recorded_day(faults=False)
    day = watch(trades)
    assert {
        state: {name: len(times) for name, times in names.items()}
        for state, names in day.seen.items()
    } == {}
    assert list(day.feed.events) == []
    assert not [k for k in day.feed.counts if k.startswith(("rejected_", "suspect_"))]


def test_a_normal_day_of_only_slow_stocks_is_not_a_stale_feed() -> None:
    trades, _ = recorded_day(faults=False)
    count = Counter(t.quote.instrument_id for t in trades)
    slowest = [name for name, _ in count.most_common()[-3:]]
    day = watch([t for t in trades if t.quote.instrument_id in slowest])
    assert list(day.feed.events) == []


def test_each_planted_fault_gets_its_flag_and_nothing_else_does() -> None:
    trades, planted = recorded_day()
    faults = {f.kind: f for f in planted}
    day = watch(trades)
    counts = day.feed.counts

    # The two gaps: stale within a minute, and good again with the first new price.
    gap, every_stock = faults["gap"], faults["feed_gap"]
    stale = day.seen[Quality.STALE]
    assert set(stale) == set(day.feed.instruments)
    assert gap.instrument_id is not None
    alone = [t for t in stale[InstrumentId(gap.instrument_id)] if t < every_stock.start]
    assert gap.start < alone[0] <= gap.start + timedelta(seconds=61)
    assert gap.end - SECOND <= alone[-1] < gap.end + timedelta(seconds=30)
    assert len(alone) == (alone[-1] - alone[0]) / SECOND + 1, "stale all the way through"
    for name, times in stale.items():
        rest = times[len(alone) :] if name == gap.instrument_id else times
        assert every_stock.start < rest[0]
        assert rest[-1] < every_stock.end + timedelta(seconds=30)
    assert [e.kind for e in day.feed.events] == ["feed.stale", "feed.recovered"]
    went, came = (e.at for e in day.feed.events)
    assert every_stock.start < went < every_stock.end
    assert every_stock.end < came < every_stock.end + timedelta(minutes=1)

    # The two odd prices show as suspect, on their own stock, until its next good price.
    suspect = day.seen[Quality.SUSPECT]
    wrong = (faults["price_spike"], faults["future_time"])
    assert set(suspect) == {f.instrument_id for f in wrong}
    for fault in wrong:
        assert fault.instrument_id is not None
        times = suspect[InstrumentId(fault.instrument_id)]
        assert abs(times[0] - fault.start) <= timedelta(seconds=4)
        assert times[-1] < fault.start + timedelta(seconds=30)

    # A repeated trade is refused and a late one is counted: neither changes the price on show.
    assert {k: n for k, n in counts.items() if k.startswith(("rejected_", "suspect_"))} == {
        "rejected_duplicate": 1,
        "suspect_backwards": 1,
        "suspect_jump": 1,
        "suspect_outside_band": 1,
        "suspect_future_time": 1,
    }
