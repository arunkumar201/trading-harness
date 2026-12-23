"""The sample market and its recorded day are the same on every run, faults and all."""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest
from harness.calendar import IST
from harness.domain import InstrumentId, Quality, Quote
from harness.ports import HistorySource, InstrumentSource, QuoteSource
from harness.risk import RiskLimits
from harness.sample import (
    DAY,
    RECORDED_DAY,
    RECORDED_FAULTS,
    Fault,
    ReplayQuotes,
    SampleMarket,
    Trade,
    read_trades,
    recorded_day,
)
from harness.sample.day import fault_list, to_lines

STOCK = InstrumentId("NSE:ZELQORA")


@pytest.fixture(scope="module")
def market() -> SampleMarket:
    return SampleMarket(end=DAY, speed=None)


@pytest.fixture(scope="module")
def trades() -> list[Trade]:
    return read_trades()


@pytest.fixture(scope="module")
def clean() -> list[Trade]:
    return recorded_day(faults=False)[0]


@pytest.fixture(scope="module")
def faults() -> dict[str, Fault]:
    return {f.kind: f for f in recorded_day()[1]}


def of(trades: list[Trade], fault: Fault) -> list[Quote]:
    quotes = [t.quote for t in trades]
    return [
        q for q in quotes if q.instrument_id == fault.instrument_id and q.sequence == fault.sequence
    ]


async def everything(source: QuoteSource, names: list[InstrumentId]) -> list[Quote]:
    return [quote async for quote in source.stream(names)]


# --- the same every time ---------------------------------------------------------------------


def digest(seed: int) -> str:
    market = SampleMarket(seed, DAY)
    names = [InstrumentId.of(i.symbol) for i in market.instruments()]
    found = sha256(repr(market.instruments()).encode())
    for bar in market.daily(names, date(2026, 11, 2), DAY):
        found.update(bar.model_dump_json().encode())
    found.update(to_lines(market.trades(names[:3], DAY)))
    return found.hexdigest()


def test_one_seed_gives_one_market() -> None:
    assert digest(7) == digest(7)
    assert digest(7) != digest(8)


def test_the_recorded_day_can_be_made_again_byte_for_byte() -> None:
    trades, faults = recorded_day()
    same = "Run python -m harness.sample and commit what it writes."
    assert sha256(to_lines(trades)).digest() == sha256(RECORDED_DAY.read_bytes()).digest(), same
    assert fault_list(faults) == RECORDED_FAULTS.read_bytes(), same
    assert RECORDED_DAY.stat().st_size < 5_000_000


def test_reading_the_file_loses_nothing(trades: list[Trade]) -> None:
    assert to_lines(trades) == RECORDED_DAY.read_bytes()


# --- the market ------------------------------------------------------------------------------


async def test_it_fits_the_ports_and_everything_is_marked(market: SampleMarket) -> None:
    instruments: InstrumentSource = market
    history: HistorySource = market
    quotes: QuoteSource = market
    assert len(instruments.instruments()) == 40
    assert all(i.name.endswith("(demo)") for i in instruments.instruments())
    assert history.synthetic and quotes.synthetic
    streamed = await everything(quotes, [STOCK])
    assert {q.quality for q in streamed} == {Quality.SIMULATED}
    assert {q.instrument_id for q in streamed} == {STOCK}


def test_the_rules_look_like_the_exchanges(market: SampleMarket) -> None:
    rules = market.rules()
    assert set(rules) == {i.symbol for i in market.instruments()}
    assert {r.tick_size for r in rules.values()} == {Decimal("0.01"), Decimal("0.05")}
    assert {r.circuit_band_pct for r in rules.values()} == {10, 20}
    assert RiskLimits(instrument_rules=rules).rule("ZELQORA") == rules["ZELQORA"]


def test_unknown_stocks_and_empty_ranges_are_left_out(market: SampleMarket) -> None:
    assert market.daily([InstrumentId("NSE:RELIANCE")], DAY, DAY) == []
    sunday = date(2026, 12, 20)
    assert market.daily([STOCK], sunday, sunday) == []
    assert market.trades([STOCK], sunday) == []


def test_a_days_trades_add_up_to_its_bar(market: SampleMarket) -> None:
    names = [InstrumentId.of(i.symbol) for i in market.instruments()]
    by_stock: dict[InstrumentId, list[Trade]] = {}
    for t in sorted(market.trades(names, DAY), key=lambda t: t.quote.exchange_ts):
        by_stock.setdefault(t.quote.instrument_id, []).append(t)
    for bar in market.daily(names, DAY, DAY):
        mine = by_stock[bar.instrument_id]
        prices = [t.quote.last for t in mine]
        assert (prices[0], max(prices), min(prices), prices[-1]) == (
            bar.open,
            bar.high,
            bar.low,
            bar.close,
        )
        assert sum(t.quantity for t in mine) == bar.volume


# --- the planted faults ----------------------------------------------------------------------


def test_nothing_else_is_wrong_with_the_day(
    trades: list[Trade], clean: list[Trade], faults: dict[str, Fault]
) -> None:
    planted = {(f.instrument_id, f.sequence) for f in faults.values()}

    def rest(some: list[Trade]) -> list[Trade]:
        return [t for t in some if (t.quote.instrument_id, t.quote.sequence) not in planted]

    def cut(t: Trade) -> bool:
        gaps = (faults["gap"], faults["feed_gap"])
        return any(
            f.instrument_id in (None, t.quote.instrument_id)
            and f.start <= t.quote.exchange_ts < f.end
            for f in gaps
        )

    assert len(faults) == 6
    assert rest(trades) == [t for t in rest(clean) if not cut(t)]


def test_the_undamaged_day_is_normal(clean: list[Trade]) -> None:
    last: dict[InstrumentId, Quote] = {}
    for quote in (t.quote for t in clean):
        before = last.get(quote.instrument_id)
        if before is not None:
            assert quote.sequence == before.sequence + 1
            assert timedelta(0) < quote.exchange_ts - before.exchange_ts <= timedelta(seconds=30)
            assert abs(quote.last / before.last - 1) < 0.01
        assert quote.exchange_ts < quote.received_ts
        last[quote.instrument_id] = quote


def test_one_stock_goes_quiet(trades: list[Trade], faults: dict[str, Fault]) -> None:
    gap = faults["gap"]
    during = {t.quote.instrument_id for t in trades if gap.start <= t.quote.exchange_ts < gap.end}
    assert len(during) == 7 and gap.instrument_id not in during
    assert gap.end - gap.start == timedelta(minutes=10)


def test_the_whole_feed_goes_quiet(trades: list[Trade], faults: dict[str, Fault]) -> None:
    gap = faults["feed_gap"]
    assert gap.end - gap.start == timedelta(minutes=2)
    assert not [t for t in trades if gap.start <= t.quote.exchange_ts < gap.end]


def test_one_trade_is_sent_twice(trades: list[Trade], faults: dict[str, Fault]) -> None:
    first, second = of(trades, faults["duplicate"])
    assert second.received_ts > first.received_ts
    assert second == first.model_copy(update={"received_ts": second.received_ts})
    sent = Counter((t.quote.instrument_id, t.quote.sequence) for t in trades)
    assert [n for n in sent.values() if n > 1] == [2]


def test_one_trade_is_late(trades: list[Trade], faults: dict[str, Fault]) -> None:
    (late,) = of(trades, faults["late"])
    assert late.received_ts - late.exchange_ts > timedelta(seconds=90)
    earlier = trades[: [t.quote for t in trades].index(late)]
    assert any(
        t.quote.instrument_id == late.instrument_id and t.quote.exchange_ts > late.exchange_ts
        for t in earlier
    )


def test_one_price_is_far_outside_the_band(
    trades: list[Trade], market: SampleMarket, faults: dict[str, Fault]
) -> None:
    (spike,) = of(trades, faults["price_spike"])
    who = spike.instrument_id
    before = market.daily([who], date(2026, 12, 18), date(2026, 12, 18))[0].close
    band = market.rules()[who.symbol].circuit_band_pct
    assert band is not None and float(spike.last / before - 1) * 100 > band
    after = [
        t.quote
        for t in trades
        if t.quote.instrument_id == who and t.quote.sequence > spike.sequence
    ]
    assert after[0].last < before * 11 / 10


def test_one_trade_is_from_the_future(trades: list[Trade], faults: dict[str, Fault]) -> None:
    (ahead,) = of(trades, faults["future_time"])
    assert ahead.exchange_ts - ahead.received_ts == timedelta(seconds=4)


def test_the_list_names_each_fault_and_its_time(faults: dict[str, Fault]) -> None:
    lines = RECORDED_FAULTS.read_text(encoding="utf-8").splitlines()[3:]
    assert len(lines) == len(faults)
    for line, fault in zip(lines, faults.values(), strict=True):
        assert line.startswith(f"{fault.start.astimezone(IST):%H:%M:%S}")
        assert f"{fault.kind}:" in line and (fault.instrument_id or "every stock") in line


# --- the replay ------------------------------------------------------------------------------


async def test_the_replay_keeps_receive_order_and_times(trades: list[Trade]) -> None:
    names = sorted({t.quote.instrument_id for t in trades})
    source: QuoteSource = ReplayQuotes(trades[::-1])
    played = await everything(source, names)
    assert played == [t.quote for t in trades]
    assert [q.received_ts for q in played] == sorted(q.received_ts for q in played)
    assert await everything(source, names[:1]) == [q for q in played if q.instrument_id == names[0]]


@pytest.mark.parametrize("speed", [1.0, 10.0])
async def test_the_replay_waits_as_long_as_the_speed_says(speed: float) -> None:
    trade = read_trades()[0]
    step = timedelta(seconds=0.1 * speed)
    later = [
        Trade(trade.quote.model_copy(update={"received_ts": trade.quote.received_ts + step * n}), n)
        for n in range(3)
    ]
    loop = asyncio.get_running_loop()
    began = loop.time()
    assert len(await everything(ReplayQuotes(later, speed=speed), [STOCK])) == 3
    assert loop.time() - began >= 0.19


async def test_as_fast_as_possible_does_not_wait(trades: list[Trade]) -> None:
    names = sorted({t.quote.instrument_id for t in trades})
    async with asyncio.timeout(10):  # the day itself takes more than six hours
        assert len(await everything(ReplayQuotes(trades), names)) == len(trades)


@pytest.mark.parametrize("speed", [0, -1])
def test_a_speed_must_move_forward(speed: float) -> None:
    with pytest.raises(ValueError, match="speed"):
        ReplayQuotes([], speed=speed)


def test_a_file_that_is_not_marked_as_sample_data_is_refused(tmp_path: Path) -> None:
    line = RECORDED_DAY.read_text(encoding="utf-8").splitlines()[0]
    path = tmp_path / "day.jsonl"
    path.write_text(line.replace('"synthetic": true', '"synthetic": false'), encoding="utf-8")
    with pytest.raises(ValueError, match="line 1: this is not marked as sample data"):
        read_trades(path)


def test_the_recorded_day_is_one_session(trades: list[Trade]) -> None:
    times = [t.quote.exchange_ts.astimezone(IST) for t in trades]
    assert {t.date() for t in times} == {DAY}
    assert datetime.combine(DAY, datetime.min.time(), IST) + timedelta(hours=9, minutes=15) == min(
        times
    )
