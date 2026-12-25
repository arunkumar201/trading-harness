"""Paper trading by the rules of the Indian market: days, prices, charges, splits and bonuses."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pandas as pd
import pytest
from harness.calendar import IST
from harness.charges import NoRates
from harness.domain import ChargeableTrade, InstrumentId, Price, Quantity
from harness.execution import BlockReason, StockDay
from harness.execution.rules import Ask
from harness.market import ShareAction
from harness.orders import OrderTicket
from harness.paper import PaperAccount
from harness.testing import FrameProvider
from harness_api.app import create_app
from harness_api.core.india import DatedCharges, IndianRules, InstrumentFile, indian_rules
from harness_api.services import Overrides
from harness_api.settings import Settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

# Friday 25 December 2026 is a holiday.
WED, THU, FRI, MON, TUE, NEXT_WED = (date(2026, 12, day) for day in (23, 24, 25, 28, 29, 30))
BONUS = ShareAction(symbol="INFY", ex_date=TUE, ratio=2)
MASTER = """\
instrument_uid,exchange,symbol,isin,name,series,sector,tick_size,lot_size,circuit_band_pct,\
valid_from,valid_to,source,closing_auction
1,NSE,INFY,INE009A01021,Infosys,EQ,,0.05,1,20,2020-01-01,2026-12-27,test,false
1,NSE,INFY,INE009A01021,Infosys,EQ,,0.10,1,5,2026-12-28,,test,false
2,NSE,GONE,INE000000001,Gone,EQ,,0.05,1,20,2020-01-01,2026-12-27,test,false
"""


class Market:
    """Closes that come in day by day, and the time."""

    def __init__(self, closes: dict[date, float], *actions: ShareAction) -> None:
        index = pd.DatetimeIndex(list(closes))
        frame = pd.DataFrame({"INFY": closes.values(), "GONE": 100.0}, index=index)
        self.prices = FrameProvider(frame, 1, actions)
        self.now = datetime.min

    def at(self, day: date, hour: int, *, closes: int | None = None) -> None:
        """Move the clock, and show that many days of closes."""
        self.now = datetime(day.year, day.month, day.day, hour, tzinfo=IST)
        self.prices.visible = closes or self.prices.visible

    def account(self, rules: IndianRules | None = None) -> PaperAccount:
        return PaperAccount(self.prices, clock=lambda: self.now, rules=rules or IndianRules())


def ticket(price: float | None = None, *, quantity: int = 100, **fields: Any) -> OrderTicket:
    kind = "MARKET" if price is None else "LIMIT"
    given = {"symbol": "INFY", "side": "BUY", "order_type": kind, "price": price}
    return OrderTicket.model_validate(given | {"quantity": quantity} | fields)


@pytest.fixture
def master(tmp_path: Path) -> Path:
    path = tmp_path / "instruments.csv"
    path.write_text(MASTER)
    return path


# --- the replayed days --------------------------------------------------------------------------


@pytest.mark.integration
async def test_india_days_across_a_holiday_and_an_ex_date(
    engine: AsyncEngine, postgres_server: str, master: Path
) -> None:
    """Through the API and PostgreSQL, as the app runs it."""
    market = Market({WED: 1500, THU: 1500, MON: 1510, TUE: 760, NEXT_WED: 765}, BONUS)
    settings = Settings(database_url=postgres_server, instruments_file=master)
    overrides = Overrides(provider=market.prices, clock=lambda: market.now, warm_up=False)
    app = create_app(settings, overrides)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://localhost") as http,
    ):

        async def place(*args: Any, **fields: Any) -> dict[str, Any]:
            order = ticket(*args, client_order_id=uuid4().hex, **fields)
            body = order.model_dump(mode="json", exclude_none=True)
            reply = await http.post("/api/v1/paper/orders", json=body)
            assert reply.status_code == 200, reply.text
            return dict(reply.json())

        async def account() -> dict[str, Any]:
            return dict((await http.get("/api/v1/paper/account")).json())

        # Thursday: 100 x 1,500.00, the worked example of #73. 178.1109 with each part in paise.
        market.at(THU, 10)
        assert (await place(1500))["status"] == "OPEN"
        assert (await place(1450.05, quantity=1))["status"] == "OPEN"
        market.at(THU, 16, closes=2)
        lower, bought = (await account())["orders"]
        assert (bought["status"], bought["average_price"]) == ("COMPLETE", "1500.00")
        assert bought["charges"] == "178.12"
        # The other one was for Thursday only.
        assert (lower["status"], lower["filled_quantity"]) == ("CANCELLED", 0)
        assert "2026-12-24" in lower["reason"]

        # Friday is a holiday.
        market.at(FRI, 11)
        refused = await place(1500)
        assert (refused["status"], refused["reason_code"]) == ("REJECTED", "NO_SESSION")
        assert refused["reason"] == (
            "NSE is shut on Friday 25 December 2026 (Christmas). "
            "The next session is on Monday 28 December 2026."
        )

        # From Monday the exchange has a band of 5% and a tick of 0.10. One stock has left.
        market.at(MON, 10)
        assert (await place(1590))["reason_code"] == "CIRCUIT_BAND"
        assert (await place(1450.05))["reason_code"] == "TICK_SIZE"
        gone = await place(100, symbol="GONE")
        assert (gone["reason_code"], "2026-12-28" in gone["reason"]) == ("NOT_TRADABLE", True)
        market.at(MON, 16, closes=3)
        before = await account()

        # Tuesday morning, before any price of the day: 1:1 bonus. Half the price is no loss.
        market.at(TUE, 9)
        after = await account()
        (held,) = after["positions"]
        assert (held["quantity"], held["average_price"], held["last_price"]) == (
            200,
            "750.00",
            "755.00",
        )
        assert (after["equity"], after["trading_state"]) == (before["equity"], "ACTIVE")
        assert (await place(760, side="SELL", quantity=200))["status"] == "OPEN"
        market.at(TUE, 16, closes=4)
        done = await account()
        assert (done["positions"], done["trading_state"]) == ([], "ACTIVE")
        # 152.00 + 4.67 + 0.15 + GST 0.87 + DP 15.34
        assert done["orders"][0]["charges"] == "173.03"
        assert app.state.services.paper.books.status == "ok"

    async with engine.connect() as connection:
        booked = await connection.execute(
            text(
                "SELECT payload->'entry'->'postings'->>'charges' FROM domain_events "
                "WHERE type = 'OrderFilled' ORDER BY at"
            )
        )
        assert [row[0] for row in booked] == ["178.12", "173.03"]


@pytest.mark.integration
async def test_india_rules_are_in_the_core_process(replayed: Any, postgres_server: str) -> None:
    core = replayed(postgres_server)
    core.now = datetime(2026, 12, 25, 11, tzinfo=IST)
    await core.start(price_wait=0, feed=False)
    refused = await core.place("holiday")
    assert (refused["status"], refused["reason_code"]) == ("REJECTED", "NO_SESSION")


# --- days ---------------------------------------------------------------------------------------


def test_an_order_from_the_evening_before_a_holiday_is_for_the_next_session() -> None:
    market = Market({THU: 1500, MON: 1510})
    account = market.account()
    market.at(THU, 18)
    assert account.place_order(ticket(1520)).status == "OPEN"
    market.at(FRI, 18)
    assert account.snapshot().orders[0].status == "OPEN"
    market.at(MON, 16, closes=2)
    assert account.snapshot().orders[0].average_price == 1510


@pytest.mark.parametrize("day", [date(2026, 12, 26), date(2026, 12, 27)])
def test_a_weekend_has_no_session(day: date) -> None:
    assert "(weekend)" in (IndianRules().shut(day) or "")


def test_a_day_nobody_has_a_calendar_for_is_refused_for_real_prices_only() -> None:
    unlisted = date(2030, 1, 2)
    assert "no NSE holiday list for 2030" in (IndianRules().shut(unlisted) or "")
    assert IndianRules(assume_weekdays=True).shut(unlisted) is None

    market = Market({date(2027, 12, 31): 1500})
    market.at(date(2027, 12, 31), 18)  # its next session is in 2028
    order = market.account().place_order(ticket(1500))
    assert (order.status, order.reason_code) == ("REJECTED", "NO_SESSION")


def test_a_preview_says_the_same_and_changes_nothing() -> None:
    market = Market({MON: 1510, TUE: 760}, BONUS)
    account = market.account()
    market.at(date(2026, 12, 27), 11)
    assert account.preview(ticket()).reason_code == "NO_SESSION"
    market.at(TUE, 10)
    before = account.to_state()
    assert account.preview(ticket(760)).allowed  # against 755, not 1,510
    assert account.to_state() == before


def test_an_order_after_a_short_special_session_does_not_fill_at_its_close() -> None:
    special = date(2024, 3, 2)  # a Saturday with trading until 12:30
    market = Market({date(2024, 3, 1): 1500, special: 1500, date(2024, 3, 4): 1500})
    account = market.account()
    market.at(special, 13)
    account.place_order(ticket(1500, quantity=1))
    market.at(special, 16, closes=2)
    assert account.snapshot().orders[0].status == "OPEN"
    market.at(date(2024, 3, 4), 16, closes=3)
    assert account.snapshot().orders[0].status == "COMPLETE"


# --- charges ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "total"),
    [(date(2024, 9, 30), "119.04"), (date(2024, 10, 1), "118.74"), (date(2023, 4, 1), "119.07")],
)
def test_charges_are_those_of_the_day(day: date, total: str) -> None:
    assert DatedCharges().charges(bought_on(day)).total == Decimal(total)


def test_an_order_on_a_day_without_charge_rates_is_refused_and_nothing_is_booked() -> None:
    with pytest.raises(NoRates, match="No NSE charge rates for 2023-03-31"):
        DatedCharges().charges(bought_on(date(2023, 3, 31)))
    early = date(2023, 3, 28)
    market = Market({early: 1500, date(2023, 3, 29): 1500, date(2023, 4, 3): 1500})
    account = market.account()
    market.at(early, 10)
    before = account.to_state()
    for ask in (account.place_order, account.preview):
        with pytest.raises(NoRates, match="starts on 2023-04-01"):
            ask(ticket(1500))
    assert account.to_state() == before
    market.at(date(2023, 4, 3), 10, closes=2)
    assert account.place_order(ticket(1500)).status == "OPEN"


def bought_on(day: date) -> ChargeableTrade:
    return ChargeableTrade(
        day=day,
        instrument_id=InstrumentId("NSE:INFY"),
        side="BUY",
        quantity=Quantity(100),
        price=Price("1000"),
    )


def test_the_dp_charge_is_taken_once_for_each_stock_and_day() -> None:
    market = Market({date(2026, 12, 22): 1500, WED: 1500, THU: 1500, MON: 1500})
    account = holding(market)
    market.at(MON, 10, closes=3)
    for _ in range(2):
        account.place_order(ticket(1500, quantity=10, side="SELL"))
    market.at(MON, 16, closes=4)
    second, first, _ = account.snapshot().orders
    # 15 + 0.46 + 0.02 + 0.09 + 15.34
    assert (first.charges, second.charges) == (Decimal("30.91"), Decimal("15.57"))


# --- splits and bonuses -------------------------------------------------------------------------


def holding(market: Market) -> PaperAccount:
    """100 shares, bought at Wednesday's close of 1,500."""
    account = market.account()
    market.at(date(2026, 12, 22), 10)
    account.place_order(ticket(1500))
    market.at(WED, 16, closes=2)
    assert account.snapshot().positions[0].quantity == 100
    return account


def test_a_close_from_before_the_bonus_may_arrive_after_it() -> None:
    before = date(2026, 12, 22)
    market = Market({before: 1500, WED: 1500, THU: 1500, MON: 1500, TUE: 750}, BONUS)
    account = holding(market)
    equity = account.snapshot().equity

    market.at(TUE, 10)  # the closes of Thursday and Monday are still missing
    assert account.snapshot().positions[0].quantity == 200
    kept = json.loads(json.dumps(account.to_state()))
    account = PaperAccount.from_state(
        kept, market.prices, clock=lambda: market.now, rules=IndianRules()
    )
    for closes in (3, 4, 5):
        market.at(TUE, 11, closes=closes)
        now = account.snapshot()
        assert (now.positions[0].quantity, now.positions[0].last_price) == (200, 750)
        assert (now.equity, now.trading_state) == (equity, "ACTIVE")
    assert account.reconcile() == []
    assert "went_ex" not in account.to_state()


def test_a_bonus_that_is_loaded_late_is_made_once() -> None:
    market = Market({date(2026, 12, 22): 1500, WED: 1500, THU: 1500, MON: 1500, TUE: 750})
    account = holding(market)
    market.at(TUE, 10, closes=4)
    assert account.snapshot().positions[0].quantity == 100
    market.prices.actions.append(BONUS)
    market.at(TUE, 16, closes=5)
    for _ in range(2):
        account.refresh()
        assert account.snapshot().positions[0].quantity == 200


# --- the instrument list ------------------------------------------------------------------------


def test_a_changed_list_is_used_and_a_broken_one_is_not(master: Path) -> None:
    rules = IndianRules(InstrumentFile(master))

    def band() -> float | None:
        rule = rules.rule("INFY", TUE)
        assert rule is not None
        return rule.circuit_band_pct

    assert band() == 5
    master.write_text(MASTER.replace("0.10,1,5,", "0.10,1,10,"))
    assert band() == 10
    master.write_text("half a file")
    assert band() == 10


def test_a_list_with_an_impossible_tick_stops_the_start(master: Path) -> None:
    master.write_text(MASTER.replace("0.10", "0.001"))
    with pytest.raises(ValueError):
        InstrumentFile(master)


def test_real_prices_without_a_list_use_the_account_s_limits() -> None:
    market = Market({THU: 1500})
    market.at(THU, 18)
    account = market.account(indian_rules(market.prices, None))
    assert account.preview(ticket(1500.01)).reason_code == "TICK_SIZE"
    assert account.preview(ticket(1500)).allowed


# --- filling from single trades, which the app doesn't do yet -------------------------------------


def test_fill_rules_take_the_day_s_band_and_tick_from_the_list(master: Path) -> None:
    market = Market({WED: 1500, THU: 1500, MON: 1510, TUE: 760}, BONUS)
    market.at(TUE, 16, closes=4)
    position = {"quantity": 200, "bought_this_session": 50}
    state = {**market.account().to_state(), "positions": {"INFY": position}}
    rules = IndianRules(InstrumentFile(master)).fill_rules(
        market.prices,
        SimpleNamespace(saved=(1, state)),  # type: ignore[arg-type]
    )
    infy = InstrumentId("NSE:INFY")
    stock = rules._stock
    assert stock(infy, MON) == StockDay(Decimal("0.1"), Decimal("0.05"), Decimal("1500.00"))
    assert stock(infy, TUE) == StockDay(Decimal("0.1"), Decimal("0.05"), Decimal("755.00"))
    assert stock(InstrumentId("NSE:GONE"), TUE) is None
    assert stock(infy, WED) is None  # no earlier close

    noon = datetime(2026, 12, 29, 12, tzinfo=IST)

    def ask(price: str, side: Any = "BUY") -> tuple[int, BlockReason | None]:
        rules.traded(infy, noon, 100_000)
        answer = rules.answer(
            Ask("one", infy, side, noon, Decimal(price), 200, Decimal("0.05"), None)
        )
        return answer.shares, answer.reason

    assert ask("792.70") == (0, BlockReason.UPPER_BAND)
    assert ask("800") == (0, BlockReason.OUTSIDE_BAND)
    assert ask("760") == (200, None)
    assert ask("760", "SELL") == (150, BlockReason.NOT_SETTLED)
