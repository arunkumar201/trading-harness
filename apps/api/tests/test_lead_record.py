"""How past leads did, on small price files written by each test."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from api_support import PROVIDER, Connect
from harness.calendar import IST
from harness.market import BhavcopyProvider
from harness_analysis.leads import Lead, LeadDay
from harness_api.lead_record import NEEDED, record
from harness_api.leads import SavedDay
from harness_api.schemas import LeadEvenings, LeadRecordView, LeadResult, LeadTotal
from oq_data import storage
from oq_data.config import DataPaths
from oq_data.corporate_actions import CorporateAction, add_actions

DAYS = [day.date() for day in pd.bdate_range("2024-06-03", periods=30)]
LATER = datetime(2024, 8, 1, tzinfo=IST)
Bar = tuple[float, float, float, float]
Store = Callable[..., BhavcopyProvider]
GONE = None


def at(price: float) -> Bar:
    """An ordinary day: it opens and closes at ``price``."""
    return (price, price * 1.005, price * 0.995, price)


def flat(price: float, days: int) -> list[Bar | None]:
    return [at(price)] * days


@pytest.fixture
def store(tmp_path: Path) -> Store:
    def write(*actions: CorporateAction, **stocks: Sequence[Bar | None]) -> BhavcopyProvider:
        paths = DataPaths(tmp_path)
        rows = [
            {
                "date": pd.Timestamp(day),
                "symbol": symbol,
                "isin": f"INE{symbol}",
                "series": "EQ",
                **dict(zip(("open", "high", "low", "close"), bar, strict=True)),
                "prev_close": bar[3],
                "volume": 1000,
                "value": 1.0,
                "trades": 1,
            }
            for symbol, bars in stocks.items()
            for day, bar in zip(DAYS, bars, strict=False)
            if bar is not None
        ]
        storage.write_eod(pd.DataFrame(rows), paths=paths)
        if actions:
            add_actions(list(actions), paths=paths)
        return BhavcopyProvider(paths)

    return write


def saved(
    *symbols: str,
    day: int = 0,
    close: float = 100,
    invalid_below: float = 95,
    exchange: str = "NSE",
) -> SavedDay:
    leads = tuple(
        Lead(
            instrument_id=f"{exchange}:{symbol}",
            rank=rank,
            rules=("breakout",),
            reasons=("Closed over its 20-day high.",),
            against=("It has risen for five days.",),
            close=Decimal(str(close)),
            invalid_below=Decimal(str(invalid_below)),
        )
        for rank, symbol in enumerate(symbols, 1)
    )
    found = LeadDay(day=DAYS[day], synthetic=False, leads=leads)
    return SavedDay(found, datetime(2024, 6, 3, 15, tzinfo=UTC))


def read(provider: BhavcopyProvider, *days: SavedDay) -> LeadRecordView:
    return record(days, provider, now=LATER, limit=500, offset=0)


def result(view: LeadRecordView, row: int = 0, horizon: int = 5) -> LeadResult:
    return next(r for r in view.rows[row].results if r.horizon == horizon)


def total(view: LeadRecordView, horizon: int = 5) -> LeadTotal:
    return next(t for t in view.totals if t.horizon == horizon)


def test_bought_at_the_next_open_and_sold_at_the_fifth_close_after_charges(store: Store) -> None:
    # Open 100 on the day after, close 110 on the fifth. The days around them must not count.
    rising = [at(100), (100, 104, 99, 103), *[at(105)] * 3, (108, 111, 107, 110), *flat(150, 3)]
    view = read(store(ACME=rising, FLAT=flat(50, 9)), saved("ACME"))
    done = result(view)
    assert (done.status, done.ended_on) == ("done", DAYS[5])
    # Of 100,000 put in: 119.04 to buy, and 129.78 to sell for 110,000.
    moved = (109_870.22 / 100_119.04 - 1) * 100
    assert done.return_pct == pytest.approx(moved, abs=1e-3)
    # The stock that did not move lost 119.04 and then 100 + 3.32 + 0.10 + 0.62 + 15.34.
    unmoved = (99_880.62 / 100_119.04 - 1) * 100
    assert done.average_pct == pytest.approx((moved + unmoved) / 2, abs=1e-3)
    assert result(view, horizon=20) == LeadResult(horizon=20, status="open")
    five = total(view)
    assert (five.finished, five.open, five.without_result, five.beat_average) == (1, 0, 0, 1)
    assert (five.mean_return_pct, five.mean_average_pct) == (done.return_pct, done.average_pct)
    later = total(view, 20)
    assert (later.finished, later.open, later.mean_return_pct) == (0, 1, None)


def test_a_split_is_no_loss_and_does_not_break_the_price(store: Store) -> None:
    split = CorporateAction("ACME", DAYS[3], "split", ratio=5)
    bars = [*flat(100, 3), *flat(20, 6)]
    view = read(store(split, ACME=bars, FLAT=flat(50, 9)), saved("ACME"))
    done = result(view)
    assert done.return_pct == pytest.approx(done.average_pct)
    assert done.return_pct == pytest.approx(-0.238, abs=1e-3)
    assert view.rows[0].broken is False
    assert (view.rows[0].close, view.rows[0].invalid_below) == (Decimal("100"), Decimal("95"))


def test_after_a_split_a_real_fall_still_breaks_the_price(store: Store) -> None:
    split = CorporateAction("ACME", DAYS[3], "split", ratio=5)
    bars = [*flat(100, 3), at(20), (20, 20, 18.9, 20), *flat(20, 4)]  # 18.9 is 94.5 before it
    assert read(store(split, ACME=bars), saved("ACME")).rows[0].broken is True


def test_the_price_breaks_during_the_day_but_not_at_it(store: Store) -> None:
    touched = [at(100), (100, 101, 95, 100), *flat(100, 3)]
    under = [at(100), (100, 101, 94.95, 100), *flat(100, 3)]
    late = [*flat(100, 21), at(50)]  # after the longest horizon
    view = read(
        store(TOUCHED=touched, UNDER=under, LATE=late, TODAY=flat(100, 22)),
        saved("TOUCHED", "UNDER", "LATE"),
        saved("TODAY", day=21),
    )
    assert [(row.symbol, row.broken) for row in view.rows] == [
        ("TODAY", None),  # no session yet
        ("TOUCHED", False),
        ("UNDER", True),
        ("LATE", False),
    ]


def test_every_lead_is_in_the_totals_also_one_with_no_result(store: Store) -> None:
    view = read(
        store(
            ACME=flat(100, 9),
            HALTED=[at(100), GONE, *flat(100, 7)],  # no trade at the open to buy at
            LOCKED=[at(100), (120, 120, 120, 120), *flat(130, 7)],  # upper circuit all day
            DELISTED=[*flat(100, 3), *[GONE] * 6],
            BACK=[*flat(100, 5), GONE, GONE, at(60), at(70)],  # sold when it trades again
        ),
        saved("ACME", "HALTED", "LOCKED", "DELISTED", "BACK", "NEVER"),
        saved("ACME", day=6),
        saved("ACME", exchange="BSE"),
    )
    first = {row.symbol: r for row in view.rows for r in row.results[:1] if row.day == DAYS[0]}
    assert {s: r.status for s, r in first.items() if s != "ACME"} == {
        "HALTED": "no_result",
        "LOCKED": "no_result",
        "DELISTED": "done",  # held to its last price, or a loser would leave the totals
        "BACK": "done",
        "NEVER": "no_result",
    }
    assert first["BACK"].ended_on == DAYS[7]
    assert first["BACK"].return_pct is not None and first["BACK"].return_pct < -40
    five = total(view)
    assert (five.finished, five.open, five.without_result) == (3, 1, 4)
    assert view.count == 8 == five.finished + five.open + five.without_result


def test_a_stock_at_its_lower_circuit_is_sold_when_someone_can_buy(store: Store) -> None:
    locked = [*flat(100, 5), (80, 80, 80, 80), at(70), at(90)]
    done = result(read(store(ACME=locked), saved("ACME")))
    assert (done.status, done.ended_on) == ("done", DAYS[6])


def test_a_page_is_newest_first_and_the_totals_cover_every_page(store: Store) -> None:
    provider = store(ACME=flat(100, 12), OTHER=flat(100, 12))
    days = [saved("ACME", "OTHER", day=day) for day in range(3)]
    page = record(days, provider, now=LATER, limit=2, offset=1)
    assert [(row.day, row.symbol) for row in page.rows] == [(DAYS[2], "OTHER"), (DAYS[1], "ACME")]
    assert (page.count, total(page).finished) == (6, 6)


def test_fewer_than_a_hundred_finished_leads_are_too_few(store: Store) -> None:
    provider = store(**{f"S{n}": flat(100, 12) for n in range(10)})
    days = [saved(*(f"S{n}" for n in range(10)), day=0)] * 9
    few = read(provider, *days, saved(*(f"S{n}" for n in range(9)), day=1))
    assert (few.needed, total(few).finished, total(few).enough) == (NEEDED, 99, False)
    enough = read(provider, *days, saved(*(f"S{n}" for n in range(10)), day=1))
    assert (total(enough).finished, total(enough).enough) == (100, True)
    assert total(enough, 20).enough is False


def test_no_leads_yet(store: Store) -> None:
    view = read(store(ACME=flat(100, 2)), saved())
    assert (view.rows, view.count) == ([], 0)
    assert [(t.horizon, t.finished, t.open) for t in view.totals] == [(5, 0, 0), (20, 0, 0)]


def evenings(provider: BhavcopyProvider, days: Sequence[date], now: datetime) -> LeadEvenings:
    lists = [saved(day=DAYS.index(day)) for day in days]
    return record(lists, provider, now=now, limit=1, offset=0).evenings


def test_evenings_that_saved_no_list_are_named_and_holidays_are_not(store: Store) -> None:
    provider = store(ACME=flat(100, 2))
    june = {day: date(2024, 6, day) for day in (14, 18, 19, 20, 21)}
    # 17 June 2024 was a holiday, and 15 and 16 a weekend. 18 June saved a list without a lead.
    lists = [june[14], june[18], june[21]]
    found = evenings(provider, lists, datetime(2024, 6, 24, 12, tzinfo=IST))
    assert (found.saved, found.expected, found.missing) == (3, 5, [june[20], june[19]])


def test_an_evening_is_missed_only_once_the_next_session_has_opened(store: Store) -> None:
    provider = store(ACME=flat(100, 2))
    lists = [date(2024, 6, 14), date(2024, 6, 18)]
    waiting = evenings(provider, lists, datetime(2024, 6, 20, 9, 14, tzinfo=IST))
    assert (waiting.saved, waiting.expected, waiting.missing) == (2, 2, [])
    opened = evenings(provider, lists, datetime(2024, 6, 20, 9, 15, tzinfo=IST))
    assert (opened.saved, opened.expected, opened.missing) == (2, 3, [date(2024, 6, 19)])


def test_no_evening_is_counted_before_the_first_list(store: Store) -> None:
    found = record([], store(ACME=flat(100, 2)), now=LATER, limit=1, offset=0).evenings
    assert found == LeadEvenings(saved=0, expected=0, missing=[])


async def test_the_route_serves_results(connect: Connect) -> None:
    symbols = [i.symbol for i in PROVIDER.instruments()]
    panel = PROVIDER.panel(symbols)
    day, end = panel["close"].index[-30], panel["close"].index[-10]
    close = panel["close"][symbols[0]].loc[day]
    found = saved(symbols[0], close=close, invalid_below=round(close / 2, 2)).list
    found = found.model_copy(update={"day": day.date(), "synthetic": True})
    async with connect() as client:
        assert await client.services.leads.save(found)
        reply = (await client.get("/api/v1/leads/record")).json()
    done = reply["rows"][0]["results"][1]
    assert (done["horizon"], done["status"], done["ended_on"]) == (20, "done", str(end.date()))
    moves = panel["close"].loc[end] / panel["open"].iloc[-29] - 1
    assert done["return_pct"] == pytest.approx(moves[symbols[0]] * 100 - 0.24, abs=0.05)
    assert done["average_pct"] == pytest.approx(float(np.mean(moves)) * 100 - 0.24, abs=0.05)
    assert reply["rows"][0]["broken"] is False
    # Every session since that list, up to the one that opened last, has none.
    missed = reply["evenings"]["missing"]
    assert (reply["evenings"]["saved"], reply["evenings"]["expected"]) == (1, len(missed) + 1)
    assert len(missed) > 20
