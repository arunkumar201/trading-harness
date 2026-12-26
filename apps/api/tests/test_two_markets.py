"""One practice account in India and in the US: each order goes by the days of its own market."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from harness.calendar import IST
from harness.charges import NoRates
from harness.intraday import OpenSession, Trade
from harness.money import money
from harness.orders import OrderTicket
from harness.paper import (
    CURRENCIES_VERSION,
    MARKETS_VERSION,
    STATE_VERSION,
    PaperAccount,
    RiskLimits,
)
from harness.tools import ToolError
from harness_api.core.usa import SampleRates, american_markets
from harness_market.exchange_rates import Rate, sample_rates
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from two_markets import FRI, FRI20, IN, MON, TUE, US, Week, order, statuses

D = Decimal


@pytest.fixture(autouse=True)
def us_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")


def reloaded(week: Week, account: PaperAccount) -> PaperAccount:
    state = json.loads(json.dumps(account.to_state()))
    again = PaperAccount.from_state(state, week.india, **week.options())
    assert json.dumps(again.to_state()) == json.dumps(state)
    assert again.reconcile() == []
    return again


def balance(account: PaperAccount, currency: str) -> tuple[Decimal, Decimal, Decimal]:
    (found,) = [b for b in account.snapshot().balances if b.currency == currency]
    return found.cash, found.equity, found.charges_paid


def play(look: Callable[[PaperAccount], object]) -> tuple[Week, PaperAccount]:
    """The orders of the week. ``look`` is called at many moments between them."""
    week = Week()
    account = week.account()

    def go(day: int, hour: int, minute: int = 0) -> None:
        week.at(day, hour, minute)
        look(account)

    order(account, IN, 10)
    order(account, US, 20)
    go(23, 16)
    go(24, 2, 45)
    go(24, 12)
    order(account, US, 5)
    go(25, 3)
    go(25, 17)
    go(26, 12)
    order(account, IN, 4)
    go(26, 17)
    go(27, 17)
    go(27, 22)
    order(account, US, 8, "SELL")
    go(27, 23, 45)
    go(28, 10)
    return week, account


def test_a_week_with_a_holiday_in_each_country_gives_the_total_worked_out_by_hand() -> None:
    _, account = play(lambda account: account.refresh())
    shown = account.snapshot()

    # Rupees. A market order pays 5 bps more, up to the next 5 paise. Charges, item by item:
    #   Mon 23: 10 at 1,510.80 = 15,108.00 and 15.11 + 0.46 + 0.02 + 0.09 + 2.27 = 17.95
    #   Thu 26:  4 at 1,530.80 =  6,123.20 and  6.12 + 0.19 + 0.01 + 0.04 + 0.92 =  7.28
    #   Cash 10,00,000 - 15,125.95 - 6,130.48 = 9,78,743.57, and 14 shares at 1,525 are 21,350.00.
    assert balance(account, "INR") == (D("978743.57"), D("1000093.57"), D("25.23"))

    # Dollars, up or down to the next cent. A buy pays 1 cent, a sale 1 cent twice:
    #   Mon 23: 20 at 50.92 = 1,018.40. Tue 24: 5 at 50.69 = 253.45.
    #   Fri 27: 8 sold at 49.69 = 397.52.
    #   Cash 10,000 - 1,018.41 - 253.46 + 397.50 = 9,125.63, and 17 shares at 49.72 are 845.24.
    assert balance(account, "USD") == (D("9125.63"), D("9970.87"), D("0.04"))

    # Together, at Friday's rate of 85.66: 9,970.87 dollars are 8,54,104.72 rupees.
    assert shown.total is not None
    assert (shown.total.currency, shown.total.equity) == ("INR", D("1854198.29"))
    # 9,125.63 dollars are 7,81,701.47.
    assert (shown.total.cash, shown.total.holdings) == (D("1760445.04"), D("93753.25"))
    (rate,) = shown.total.rates
    assert (rate.currency, rate.rate, rate.source, rate.synthetic) == (
        "USD",
        D("85.66"),
        "sample",
        True,
    )
    assert rate.as_of == datetime(2026, 11, 27, 13, tzinfo=IST)
    assert account.equity() == shown.total.equity  # what the limits go by
    assert [(p.symbol, p.currency, p.last_price, p.priced_on) for p in shown.positions] == [
        (IN, "INR", D("1525.00"), None),
        (US, "USD", D("49.72"), FRI),
    ]
    assert account.reconcile() == []


def test_it_makes_no_difference_how_often_the_account_is_looked_at() -> None:
    week, often = play(lambda account: account.refresh())
    _, seldom = play(lambda account: None)  # only when an order is placed
    seldom._clock = week.clock
    seldom.refresh()
    first, second = often.to_state(), seldom.to_state()
    for state in (first, second):  # when a fill was noticed is not the same
        for entry in state["ledger"]["entries"]:
            entry.pop("at")
    assert first == second


def test_noon_in_india_a_us_order_waits_for_new_york_and_an_indian_one_does_not() -> None:
    week = Week()
    account = week.account()
    indian, american = order(account, IN, 1), order(account, US, 1)
    assert (indian.status, american.status) == ("OPEN", "OPEN")
    assert american.fills_on == MON and american.fills_in == "CLOSE"
    week.at(23, 16)
    assert statuses(account) == [(US, "OPEN"), (IN, "COMPLETE")]
    week.at(24, 2, 29)  # 15:59 in New York
    assert statuses(account)[0] == (US, "OPEN")
    week.at(24, 2, 30)
    american = account.snapshot().orders[0]
    assert (american.status, american.average_price) == ("COMPLETE", D("50.92"))
    assert american.filled_at == datetime(2026, 11, 23, 21, tzinfo=UTC)


def test_trades_during_the_indian_day_fill_only_the_indian_order() -> None:
    week = Week()
    account = week.account()
    indian, american = order(account, IN, 1), order(account, US, 1)
    week.at(23, 12, 1)
    account.offer(OpenSession(MON))
    account.match({IN: Trade(D("1505.00"), week.now)})
    states = {o.id: (o.status, o.fills_in) for o in account.snapshot().orders}
    assert states == {indian.id: ("COMPLETE", "DAY"), american.id: ("OPEN", "CLOSE")}


def test_each_country_keeps_its_own_holidays() -> None:
    week = Week()
    account = week.account()
    week.at(24, 12)
    refused = order(account, IN, 1)
    assert (refused.status, refused.reason_code) == ("REJECTED", "NO_SESSION")
    assert refused.reason == (
        "NSE is shut on Tuesday 24 November 2026 (Prakash Gurpurb Sri Guru Nanak Dev). "
        "The next session is on Wednesday 25 November 2026."
    )
    assert order(account, US, 1).fills_on == TUE
    week.at(26, 12)
    refused = order(account, US, 1)
    assert (refused.status, refused.reason_code) == ("REJECTED", "NO_SESSION")
    assert refused.reason == (
        "NYSE is shut on Thursday 26 November 2026 (Thanksgiving Day). "
        "The next session is on Friday 27 November 2026."
    )
    assert order(account, IN, 1).status == "OPEN"


def test_a_us_order_is_for_the_day_it_is_in_new_york() -> None:
    week = Week()
    account = week.account()
    week.at(25, 1, 59)  # still Tuesday there, 15:29
    assert order(account, US, 1).fills_on == TUE
    week.at(25, 2, 1)  # its close is partly known, so this one is for Wednesday
    assert order(account, US, 1).fills_on == date(2026, 11, 25)
    week.at(27, 22, 59)  # Friday closes at 13:00, which is 23:30 in India
    assert order(account, US, 1).fills_on == FRI
    week.at(27, 23, 1)
    assert order(account, US, 1).fills_on == date(2026, 11, 30)
    week.at(28, 2)  # Friday evening there, and Saturday in India
    assert order(account, US, 1).fills_on == date(2026, 11, 30)
    week.at(28, 12)
    assert order(account, US, 1).reason_code == "NO_SESSION"


def test_a_us_order_that_does_not_fill_ends_with_the_us_session() -> None:
    week = Week()
    account = week.account()
    order(account, US, 1, order_type="LIMIT", price="48.00")
    week.at(23, 17)
    assert statuses(account) == [(US, "OPEN")]  # the Indian close doesn't end it
    week.at(24, 3)
    (ended,) = account.snapshot().orders
    assert ended.status == "CANCELLED"
    assert ended.reason == "It didn't fill in the session of 2026-11-23, so it has ended."


def test_us_prices_go_in_cents_and_have_no_daily_band() -> None:
    week = Week()
    account = week.account()
    assert order(account, US, 1, order_type="LIMIT", price="51.33").status == "OPEN"
    assert order(account, IN, 1, order_type="LIMIT", price="1500.01").reason_code == "TICK_SIZE"
    account.set_limits(RiskLimits(price_collar_pct=50), operator="arun", reason="wider")
    far = {"order_type": "LIMIT", "price": "65.00"}  # 27% over the close of 51.34
    assert order(account, US, 1, **far).status == "OPEN"
    assert order(account, IN, 1, **(far | {"price": "1900.00"})).reason_code == "CIRCUIT_BAND"


def test_shares_bought_today_can_be_sold_today_in_the_us_and_not_in_india() -> None:
    week = Week()
    account = week.account()
    order(account, IN, 10)
    order(account, US, 10)
    week.at(23, 17)
    assert order(account, IN, 10, "SELL").reason_code == "NOT_SELLABLE"
    week.at(24, 3)  # 16:30 in New York, on the day they were bought
    assert order(account, US, 10, "SELL").status == "OPEN"
    assert order(account, US, 1, "SELL").reason_code == "NOT_SELLABLE"  # all are promised


def test_a_stop_reaches_the_orders_of_both_markets() -> None:
    week = Week()
    account = week.account()
    order(account, IN, 1)
    order(account, US, 1)
    assert account.set_kill_switch(True, "Lunch").trading_state == "HALTED"
    assert statuses(account) == [(US, "CANCELLED"), (IN, "CANCELLED")]
    for symbol in (IN, US):
        assert order(account, symbol, 1).reason_code == "TRADING_HALTED"
    week.at(24, 12)
    assert account.snapshot().positions == []


@pytest.mark.parametrize("why", ["none", "too old"])
def test_without_a_rate_known_lately_only_the_us_order_is_refused(
    monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    week = Week()
    account = week.account()
    order(account, US, 10)
    week.at(24, 12)
    account.refresh()
    worth = account.equity()

    def published(start: date, end: date) -> list[Rate]:
        """Nothing since Wednesday 18 November, or nothing at all."""
        return [] if why == "none" else sample_rates(start, date(2026, 11, 18))

    monkeypatch.setattr("harness_api.core.usa.sample_rates", published)
    week.at(25, 21)  # the rate of the 18th is over five days old
    refused = order(account, US, 1)
    assert (refused.status, refused.reason_code) == ("REJECTED", "NO_EXCHANGE_RATE")
    assert order(account, IN, 1).status == "OPEN"
    # What is held still counts, by the last rate that was known.
    assert account.snapshot().total is not None and abs(account.equity() - worth) < 1000
    assert account.set_kill_switch(True, "Lunch").trading_state == "HALTED"


def test_a_loss_in_new_york_stops_the_account_in_india_too() -> None:
    week = Week()
    account = week.account()
    # 100 shares at 51.34 plus 5 bps are 5,137 dollars, or 4,40,754.60 rupees at 85.80.
    limits = RiskLimits(max_order_value=D("440754.59"), max_daily_loss=D(4_000))
    account.set_limits(limits, operator="arun", reason="small")
    assert order(account, US, 100).reason_code == "MAX_ORDER_VALUE"
    more = limits.model_copy(update={"max_order_value": D("440754.60")})
    account.set_limits(more, operator="arun", reason="one paisa more")
    assert order(account, US, 100).status == "OPEN"
    week.at(25, 21)
    order(account, US, 5, order_type="LIMIT", price="48.00")
    assert account.trading_state == "ACTIVE"
    # Wednesday's close in New York is 53 cents lower: 53 dollars, or 4,542.10 rupees at 85.70.
    week.at(26, 2, 45)
    shown = account.snapshot()
    assert shown.trading_state == "HALTED"
    assert "in the session of 2026-11-25" in (shown.trading_state_reason or "")
    assert {o.status for o in shown.orders} == {"CANCELLED", "COMPLETE", "REJECTED"}
    week.at(26, 12)
    assert order(account, IN, 1).reason_code == "TRADING_HALTED"


def test_the_day_of_the_account_stays_the_indian_one() -> None:
    week = Week()
    account = week.account()
    account.drain_events()
    order(account, US, 100)
    week.at(24, 12)  # a close in New York, and none in India
    assert (account.snapshot().as_of, account.day_result().session) == (MON, MON)
    week.at(25, 17)
    account.refresh()
    started = [e.payload["session"] for e in account.drain_events() if e.type == "SessionStarted"]
    assert started == ["2026-11-23", "2026-11-25"]


def test_a_year_without_us_charges_takes_no_us_order_and_holds_up_no_indian_one() -> None:
    week = Week({FRI20: 1500.0, date(2026, 12, 30): 1500.0, date(2026, 12, 31): 1500.0})
    week.now = datetime(2026, 12, 31, 21, tzinfo=IST)  # 10:30 in New York
    account = week.account()
    waiting = order(account, US, 1)
    assert waiting.fills_on == date(2026, 12, 31)
    week.now = datetime(2027, 1, 1, 2, 15, tzinfo=IST)  # 15:45 there, so for the next session
    with pytest.raises(NoRates, match="No NYSE charge rates for 2027-01-04"):
        order(account, US, 1)
    assert order(account, IN, 1).status == "OPEN"
    week.now = datetime(2027, 1, 1, 12, tzinfo=IST)
    shown = {o.symbol: (o.status, o.fills_on) for o in account.snapshot().orders}
    assert shown[US] == ("COMPLETE", date(2026, 12, 31))
    # Nasdaq has no holiday list for 2027 yet, and that stops nothing else either.
    week.now = datetime(2027, 1, 1, 22, tzinfo=IST)
    with pytest.raises(NoRates, match="No NASDAQ charge rates for 2027-01-01"):
        order(account, "NASDAQ:COBALTYN", 1)
    assert order(account, IN, 1).status == "OPEN"


asked = st.lists(
    st.tuples(
        st.integers(1, 9),  # hours until then
        st.sampled_from([IN, US, "NASDAQ:COBALTYN"]),
        st.sampled_from(["BUY", "BUY", "SELL"]),
        st.integers(1, 40),
        st.sampled_from([None, None, "0.99", "1.01"]),
    ),
    min_size=5,
    max_size=25,
)
NEAR = {IN: D(1520), US: D(50), "NASDAQ:COBALTYN": D(212)}


@settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(asked)
def test_random_orders_in_a_week_keep_sound_books_however_often_they_are_looked_at(
    asked: list[tuple[int, str, str, int, str | None]],
) -> None:
    weeks = [Week(), Week()]
    often, seldom = (week.account() for week in weeks)
    start = weeks[0].now
    for hours, symbol, side, quantity, limit in asked:
        for _ in range(hours):
            weeks[0].now += timedelta(hours=1)
            often.refresh()
            assert often.reconcile() == []
        weeks[1].now = weeks[0].now
        price = None if limit is None else money(NEAR[symbol] * D(limit))
        more = {} if price is None else {"order_type": "LIMIT", "price": price}
        views = [order(account, symbol, quantity, side, **more) for account in (often, seldom)]
        assert views[0] == views[1]
        often = reloaded(weeks[0], often)
        for account in (often, seldom):
            assert account.reconcile() == []
            assert all(b.cash >= 0 for b in account.snapshot().balances)
    assert weeks[0].now > start
    assert often.snapshot().balances == seldom.snapshot().balances
    assert often.to_state()["peak_equity"] == seldom.to_state()["peak_equity"]
    assert often.day_result() == seldom.day_result()


# --- saving, and a market that closes again -------------------------------------------------------


def test_the_saved_account_knows_the_day_of_each_market() -> None:
    week = Week()
    account = week.account()
    assert account.to_state()["version"] == CURRENCIES_VERSION
    order(account, US, 10)
    order(account, IN, 10)
    week.at(24, 12)
    account.refresh()
    state = account.to_state()
    assert state["version"] == MARKETS_VERSION
    assert (state["session"], state["abroad"]) == (
        "2026-11-23",
        {"NYSE": "2026-11-23", "NASDAQ": "2026-11-23"},
    )
    again = reloaded(week, account)
    assert again.snapshot() == account.snapshot()
    week.at(25, 12)
    assert again.snapshot() == account.snapshot()
    assert again.snapshot().positions[1].last_price == D("50.66")


def test_an_account_from_before_opens_and_gets_its_first_dollars_once() -> None:
    week = Week()
    old = PaperAccount(week.india, clock=week.clock, rules=week.rules)
    order(old, IN, 100)
    week.at(23, 17)
    old.refresh()
    state = json.loads(json.dumps(old.to_state()))
    assert state["version"] == STATE_VERSION
    before = old.equity()

    account = PaperAccount.from_state(state, week.india, **week.options())
    assert account.to_state() == state  # nothing changes until it gets dollars
    lost = account.day_result().loss
    account.drain_events()
    account.open_purse("USD", D("10000.00"), reason="The US market is open.")
    account.open_purse("USD", D("10000.00"), reason="The US market is open.")
    assert balance(account, "USD") == (D("10000.00"), D("10000.00"), D("0.00"))
    assert account.equity() == before + D("857400.00")  # at 85.74
    assert account.day_result().loss == lost  # it hides no loss
    (event,) = account.drain_events()
    assert (event.type, event.payload["added"]) == ("LedgerCorrected", "857400.00")
    assert account.reconcile() == []


def test_first_dollars_loosen_no_drawdown_limit() -> None:
    week = Week({FRI20: 1500.0, MON: 1500.0, date(2026, 11, 25): 1275.0})
    limits = RiskLimits(
        max_order_value=D(10_000_000), max_position_pct=100, max_sector_pct=100,
        max_daily_loss=D(10_000_000), price_collar_pct=50,
    )  # fmt: skip
    old = PaperAccount(week.india, limits=limits, clock=week.clock, rules=week.rules)
    order(old, IN, 660)
    week.at(25, 17)  # down 15% on nearly everything, with a limit of 20%
    old.refresh()
    state = old.to_state()
    fall = 1 - old.equity() / D(state["peak_equity"])
    account = PaperAccount.from_state(state, week.india, **week.options())
    account.open_purse("USD", D("10000.00"), reason="The US market is open.")
    after = 1 - account.equity() / D(account.to_state()["peak_equity"])
    assert D("0.14") < fall < D("0.16")
    assert abs(after - fall) < D("0.000001")


@pytest.mark.parametrize("why", ["the company", "the server"])
def test_a_market_that_closes_again_holds_up_nothing(
    monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    week = Week()
    account = week.account()
    order(account, US, 10)
    week.at(24, 12)
    order(account, US, 5)
    state = json.loads(json.dumps(account.to_state()))
    if why == "the server":
        monkeypatch.delenv("US_SAMPLE_MARKET")
        assert american_markets(week.clock) == {}
    account = PaperAccount.from_state(state, week.india, **(week.options() | {"abroad": {}}))
    assert account.trading_state == "ACTIVE"

    week.at(25, 12)
    shown = account.snapshot()
    waiting, bought = shown.orders
    assert (waiting.status, waiting.reason_code) == ("CANCELLED", "NOT_TRADABLE")
    assert waiting.reason == "Cancelled because New York Stock Exchange was switched off here."
    assert bought.status == "COMPLETE"
    (held,) = shown.positions
    assert (held.quantity, held.last_price, held.priced_on) == (10, D("50.89"), MON)
    assert account.unpriced() == []
    for side in ("BUY", "SELL"):
        with pytest.raises(ToolError, match="New York Stock Exchange takes no orders here"):
            order(account, US, 1, side)
    assert order(account, IN, 1).status == "OPEN"
    week.at(25, 17)
    assert statuses(account)[0] == (IN, "COMPLETE")
    assert account.set_kill_switch(True, "Lunch").trading_state == "HALTED"
    assert account.reconcile() == []


def test_an_indian_order_can_be_checked_while_a_us_one_waits_in_a_market_that_closed() -> None:
    """The chat drafts an order without a use of the account that would cancel the US one first."""
    week = Week()
    account = week.account()
    order(account, US, 5)
    state = json.loads(json.dumps(account.to_state()))
    account = PaperAccount.from_state(state, week.india, **(week.options() | {"abroad": {}}))
    checked = account.preview(OrderTicket(symbol=IN, side="BUY", quantity=1))
    assert (checked.allowed, checked.currency) == (True, "INR")
    assert account.to_state() == state


def test_a_us_share_that_can_get_no_more_prices_holds_up_no_start() -> None:
    """Nasdaq has no holiday list for 2027, so nobody can trade there. ``core`` asks this at each
    start, and stops an account that lacks a price."""
    nasdaq, start = "NASDAQ:COBALTYN", date(2026, 12, 29)
    days = [start + timedelta(days=n) for n in (0, 1, 2, 3, 6)]
    week = Week(dict.fromkeys(days, 1500.0))
    week.now = datetime(2026, 12, 30, 12, tzinfo=IST)
    account = week.account()
    for symbol in (IN, US, nasdaq):
        order(account, symbol, 1)
    week.now = datetime(2027, 1, 5, 12, tzinfo=IST)
    assert [p.symbol for p in account.snapshot().positions] == [IN, nasdaq, US]
    assert account.unpriced() == []
    # One that still trades and has no new price is found as ever.
    monday = datetime(2027, 1, 4, 12, tzinfo=IST)
    late = american_markets(lambda: min(week.now, monday - timedelta(days=5)))
    state = json.loads(json.dumps(account.to_state()))
    behind = PaperAccount.from_state(state, week.india, **(week.options() | {"abroad": late}))
    assert behind.unpriced() == [US]


def test_a_stop_needs_neither_us_prices_nor_a_rate() -> None:
    week = Week()
    account = week.account()
    order(account, US, 10)
    week.at(24, 12)
    order(account, US, 5)
    state = json.loads(json.dumps(account.to_state()))

    class Down:
        synthetic = True

        def __getattr__(self, name: str) -> object:
            raise OSError("no prices")

    down = {"NYSE": Down(), "NASDAQ": Down()}
    options = week.options() | {"abroad": down, "rates": lambda currency, day: None}
    account = PaperAccount.from_state(state, week.india, **options)
    shown = account.set_kill_switch(True, "Lunch")
    assert (shown.trading_state, shown.orders[0].status) == ("HALTED", "CANCELLED")
    assert account.use().at_stake > 0


def test_the_made_up_rate_is_the_one_that_was_known_then() -> None:
    now = datetime(2026, 11, 27, 13, 29, tzinfo=IST)  # a day's rate is known at 13:30
    rates = SampleRates(lambda: now)
    found = rates("USD", FRI)
    assert found is not None and found.value == D("85.68")  # still Thursday's
    now = datetime(2026, 12, 20, tzinfo=IST)
    assert (found := rates("USD", FRI)) is not None and found.value == D("85.66")
    assert rates("EUR", FRI) is None
