"""A backtest and paper trading make the same orders on the same sessions.

    uv run --all-packages pytest tests/parity

Both use the same strategy, limits, exchange rules, slippage, starting cash and prices. Paper
trading runs in the real ``core`` process on PostgreSQL. It fills at daily closes there, or during
the day as with ``PRACTICE_FILLS``, at a price that is the close to be (``by_day.py``).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import harness.paper
import pytest
from by_day import assert_same_by_day, stopped_before_the_close
from compare import IGNORED, IGNORED_IDS, IGNORED_TIMES, Decision, assert_same, story
from core_support import PERSON, check_the_books
from days import HARD_DAY, PLAYS, RECORDED, Play
from harness.money import money
from harness.sample import DAY, read_trades
from harness.strategy import Signal
from harness_api.context import set_caller
from parity_core import one_tick_more
from side import backtest, paper_in_core, paper_in_memory
from sqlalchemy.ext.asyncio import AsyncEngine

plays = pytest.mark.parametrize("name", PLAYS)


@pytest.fixture(autouse=True)
def _caller() -> None:
    set_caller(PERSON)


# --- the days -------------------------------------------------------------------------------------


def test_the_recorded_day_s_closes_are_its_last_trades(tmp_path: Path) -> None:
    trades = sorted(read_trades(), key=lambda t: t.quote.sequence)
    last = {t.quote.instrument_id.symbol: t for t in trades}
    closes = PLAYS["recorded"].source().raw_closes(RECORDED, start=DAY).iloc[-1]
    assert {s: float(t.quote.last) for s, t in last.items()} == closes.to_dict()

    result, events = backtest(PLAYS["recorded"], tmp_path)
    assert {f.side for f in result.fills if f.day == DAY} == {"BUY", "SELL"}
    assert {"Signal", "Target", "OrderAccepted"} <= {e.kind for e in events if e.day == str(DAY)}


def test_the_hard_day_has_a_lock_a_halt_and_refused_orders(tmp_path: Path) -> None:
    result, events = backtest(PLAYS["hard"], tmp_path)
    assert result.blocked == {"UPPER_BAND": 2}
    assert result.stopped_on == HARD_DAY
    assert set(result.refusals) == {"LOT_SIZE", "TRADING_HALTED"}
    assert {e.kind for e in events if e.day == str(HARD_DAY)} == {
        *("SessionStarted", "OrderFilled", "OrderExpired", "TradingStateChanged"),
        *("Signal", "Target", "OrderDenied"),
    }
    assert "SharesSplit" in {e.kind for e in events}


# --- the comparison -------------------------------------------------------------------------------


def test_only_ids_and_times_are_ignored() -> None:
    assert IGNORED == IGNORED_IDS | IGNORED_TIMES
    assert {
        *("id", "account_id", "order_id", "fill_id", "client_order_id", "trace_id")
    } == IGNORED_IDS
    assert {"at", "placed_at"} == IGNORED_TIMES


def test_every_other_field_counts(tmp_path: Path) -> None:
    _, events = backtest(PLAYS["hard"], tmp_path)
    for n, event in enumerate(events):
        for path in event.fields:
            changed = replace(event, fields={**event.fields, path: "something else"})
            with pytest.raises(AssertionError, match=f"Event {n + 1} differs"):
                assert_same(events, [*events[:n], changed, *events[n + 1 :]])
    with pytest.raises(AssertionError, match="nothing more"):
        assert_same(events, events[:-1])


def test_a_decision_goes_before_the_orders_it_led_to() -> None:
    day = date(2026, 12, 21)
    order = {"order": {"reason_code": None}}
    events = [
        {"type": "SessionStarted", "sequence": 1, "payload": {"session": str(day)}},
        {"type": "OrderFilled", "sequence": 2, "payload": order},
        {"type": "OrderAccepted", "sequence": 3, "payload": order},
    ]
    told = story(events, {day: Decision([Signal("A")], {"A": 0.5})}, date(2026, 12, 18))
    assert [e.kind for e in told] == [
        *("SessionStarted", "OrderFilled", "Signal", "Target", "OrderAccepted")
    ]


# --- the same orders ------------------------------------------------------------------------------


@plays
def test_the_paper_account_alone(name: str, tmp_path: Path) -> None:
    _, expected = backtest(PLAYS[name], tmp_path)
    assert_same(expected, paper_in_memory(PLAYS[name], tmp_path))


@plays
async def test_paper_trading_in_core(name: str, engine: AsyncEngine, tmp_path: Path) -> None:
    _, expected = backtest(PLAYS[name], tmp_path)
    assert_same(expected, await paper_in_core(PLAYS[name], name, engine, tmp_path))
    if name == "recorded":  # this check doesn't count the shares that a bonus adds
        await check_the_books(engine)


def _closes(play: Play) -> Any:
    source = play.source()

    def close(symbol: str, day: date) -> Decimal:
        return money(float(source.raw_closes([symbol], start=day, end=day).iloc[-1, 0]))

    return close


@plays
async def test_paper_trading_that_fills_during_the_day(
    name: str, engine: AsyncEngine, redis_server: Any, tmp_path: Path
) -> None:
    _, expected = backtest(PLAYS[name], tmp_path)
    paper = await paper_in_core(PLAYS[name], name, engine, tmp_path, redis_url=redis_server.url)
    if name == "hard":  # the loss limit stops trading while LOCKED, at its band, still waits
        expected = stopped_before_the_close(expected, "LOCKED")
    assert_same_by_day(expected, paper, _closes(PLAYS[name]))
    assert sum(event.kind == "OrderFilled" for event in paper) >= 6


# --- a planted difference -------------------------------------------------------------------------


def test_one_tick_of_slippage_is_found_in_the_account(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, expected = backtest(PLAYS["recorded"], tmp_path)
    monkeypatch.setattr(harness.paper, "market_price", harness.paper.market_price)  # put it back
    one_tick_more()
    with pytest.raises(AssertionError) as found:
        assert_same(expected, paper_in_memory(PLAYS["recorded"], tmp_path))
    _shows_the_first_fill(str(found.value))


async def test_one_tick_of_slippage_is_found_in_core(engine: AsyncEngine, tmp_path: Path) -> None:
    _, expected = backtest(PLAYS["recorded"], tmp_path)
    paper = await paper_in_core(PLAYS["recorded"], "recorded", engine, tmp_path, "slippage")
    with pytest.raises(AssertionError) as found:
        assert_same(expected, paper)
    _shows_the_first_fill(str(found.value))


async def test_one_tick_of_slippage_is_found_in_a_fill_during_the_day(
    engine: AsyncEngine, redis_server: Any, tmp_path: Path
) -> None:
    play = PLAYS["recorded"]
    _, expected = backtest(play, tmp_path)
    paper = await paper_in_core(
        play, "recorded", engine, tmp_path, "slippage", redis_url=redis_server.url
    )
    with pytest.raises(AssertionError, match="OrderFilled in the backtest") as found:
        assert_same_by_day(expected, paper, _closes(play))
    assert "entry.fill.price" in str(found.value)


def _shows_the_first_fill(report: str) -> None:
    lines = report.splitlines()
    assert lines[0].endswith("OrderFilled in the backtest.")
    left, right = lines.index("--- backtest"), lines.index("--- paper")
    for start in (left, right):
        assert all(line.startswith("  ") for line in lines[start + 1 : start + 11])
        assert lines[start + 11].startswith("> ") and "OrderFilled" in lines[start + 11]
    prices = next(line for line in lines if line.startswith("  entry.fill.price: "))
    ours, theirs = (float(p.strip(' "')) for p in prices.split(": ")[1].split(" | "))
    assert round(abs(ours - theirs), 2) == 0.05
