"""A practice account with rupees and dollars: each share is paid from the cash of its own."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from harness.domain import CurrencyMismatch, Money
from harness.ledger import Entry
from harness.market import ShareAction
from harness.orders import OrderTicket, OrderView
from harness.paper import CURRENCIES_VERSION, STATE_VERSION, PaperAccount
from harness.risk import RiskLimits
from harness.risk.state import Actor, ActorKind
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import ToolError
from hypothesis import given, settings
from hypothesis import strategies as st

D = Decimal
IN, US = "INFY", "NYSE:HARBYLUX"
PERSON: dict[str, Any] = {"operator": "arun", "reason": "a reason"}
ARUN = Actor(ActorKind.PERSON, "arun", admin=True, fresh_login=True)
LOOSE = RiskLimits(
    max_order_value=D(100_000_000),
    max_position_pct=100,
    max_sector_pct=100,
    max_daily_loss=D(100_000_000),
    max_drawdown_pct=100,
    max_orders_per_second=9,
)


@pytest.fixture(autouse=True)
def us_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")


class Rates:
    """One rate that a test can change or take away."""

    def __init__(self, dollar: str | None = "85.40") -> None:
        self.dollar = None if dollar is None else D(dollar)

    def __call__(self, currency: str, day: date) -> Decimal | None:
        return self.dollar if currency == "USD" else None


def desk(
    closes: dict[str, list[float]] | None = None,
    *,
    dollars: str | None = "10000.00",
    rates: Rates | None = None,
    limits: RiskLimits = LOOSE,
    actions: tuple[ShareAction, ...] = (),
) -> PaperAccount:
    prices = closes or {IN: [1500.0] * 6, US: [64.0] * 6}
    provider = FrameProvider(frame(prices, start="2026-12-07"), 1, actions)
    return PaperAccount(
        provider,
        1_000_000,
        limits,
        clock=SessionClock(provider),
        account_id="default-two",
        other_cash=None if dollars is None else {"USD": D(dollars)},
        rates=rates or Rates(),
    )


def order(account: PaperAccount, symbol: str, side: str, quantity: int, **more: Any) -> OrderView:
    fields = {"symbol": symbol, "side": side, "quantity": quantity} | more
    return account.place_order(OrderTicket.model_validate(fields))


def next_day(account: PaperAccount) -> None:
    account.provider.advance()  # type: ignore[attr-defined]
    account.refresh()


def reloaded(account: PaperAccount, rates: Rates | None = None) -> PaperAccount:
    state = json.loads(json.dumps(account.to_state()))
    again = PaperAccount.from_state(
        state, account.provider, clock=account._clock, rates=rates or account._rates
    )
    assert json.dumps(again.to_state()) == json.dumps(state)
    return again


def balance(account: PaperAccount, currency: str) -> dict[str, Decimal]:
    (found,) = [b for b in account.snapshot().balances if b.currency == currency]
    return found.model_dump(exclude={"currency"})


def test_each_share_is_paid_from_the_cash_of_its_own_currency() -> None:
    account = desk({IN: [1500, 1500, 1520], US: [64, 64, 65]})
    assert order(account, IN, "BUY", 10).currency == "INR"
    assert order(account, US, "BUY", 100).currency == "USD"
    next_day(account)
    next_day(account)
    shown = account.snapshot()
    # With slippage of 5 bps, rounded up to 5 paise or cents: 1500.75 and 64.05. India's charges are
    # those of the broker, the US takes one cent for the audit trail.
    assert {(p.symbol, p.currency, p.average_price, p.market_value) for p in shown.positions} == {
        (IN, "INR", D("1500.75"), D("15200.00")),
        (US, "USD", D("64.05"), D("6500.00")),
    }
    assert balance(account, "USD") == {
        "cash": D("3594.99"),  # 10,000 - 6,405 - 0.01
        "equity": D("10094.99"),
        "starting_cash": D("10000.00"),
        "realised_pnl": D(0),
        "unrealised_pnl": D("95.00"),
        "charges_paid": D("0.01"),
    }
    rupees = balance(account, "INR")
    assert rupees["cash"] == D(1_000_000) - D("15007.50") - rupees["charges_paid"]
    assert rupees["unrealised_pnl"] == D("192.50")
    # The amounts of the account itself are the rupees, with no dollar in them.
    assert {name: getattr(shown, name) for name in rupees} == rupees
    # Only the limits count everything together.
    assert account.equity() == rupees["equity"] + D("862112.15")  # 10,094.99 at 85.40
    assert reloaded(account).snapshot() == shown


@pytest.mark.parametrize("dollars", [None, "0.00", "100.00"])
def test_a_us_order_without_enough_dollars_is_refused_whatever_the_rupees(
    dollars: str | None,
) -> None:
    account = desk(dollars=dollars)
    before = account.to_state()["cash"]
    refused = order(account, US, "BUY", 2)
    assert (refused.status, refused.reason_code) == ("REJECTED", "INSUFFICIENT_CASH")
    assert refused.reason == (
        f"This needs $128.11 with charges, and ${dollars or '0.00'} is available."
    )
    assert order(account, IN, "BUY", 100).status == "OPEN"  # 1.5 lakh rupees are there
    assert account.to_state()["cash"] == before


def test_an_indian_order_never_takes_dollars() -> None:
    account = desk(dollars="1000000.00")
    refused = order(account, IN, "BUY", 700)
    assert refused.reason_code == "INSUFFICIENT_CASH"
    assert "₹1,000,000.00 is available" in (refused.reason or "")


def test_waiting_orders_hold_cash_in_their_own_currency_only() -> None:
    account = desk(dollars="10000.00")
    assert order(account, US, "BUY", 100).status == "OPEN"  # holds 6,405.01 dollars
    assert order(account, US, "BUY", 100).reason_code == "INSUFFICIENT_CASH"
    assert order(account, IN, "BUY", 600).status == "OPEN"  # and none of the rupees


def test_limits_count_dollars_in_rupees() -> None:
    tight = LOOSE.model_copy(update={"max_order_value": D(200_000)})
    account = desk(limits=tight, dollars="100000.00")
    assert order(account, US, "BUY", 36).status == "OPEN"  # 2,305.80 dollars are 1.97 lakh
    refused = order(account, US, "BUY", 37)
    assert (refused.reason_code, refused.reason) == (
        "MAX_ORDER_VALUE",
        "The order is worth about ₹202,385.19, over the ₹200,000.00 limit for one order.",
    )
    # The account is worth 18.54 lakh. 34 shares are 1.86 lakh of it, and 33 are 1.80.
    account = desk(limits=LOOSE.model_copy(update={"max_position_pct": 10}), dollars="10000.00")
    assert order(account, US, "BUY", 34).reason_code == "MAX_POSITION"
    assert order(account, US, "BUY", 33).status == "OPEN"


def test_a_loss_in_dollars_stops_the_account_at_a_limit_in_rupees() -> None:
    limits = LOOSE.model_copy(update={"max_daily_loss": D(30_000)})
    account = desk({IN: [1500] * 4, US: [64, 64, 60, 60]}, limits=limits)
    order(account, US, "BUY", 100)
    next_day(account)
    next_day(account)  # 400 dollars less, which are 34,160 rupees
    shown = account.snapshot()
    assert shown.trading_state == "HALTED"
    assert "lost ₹34,160.00 in the session" in (shown.trading_state_reason or "")


@pytest.mark.parametrize("rate", [None, "0", "-85", "NaN", "Infinity"])
def test_without_a_rate_an_order_in_dollars_is_refused(rate: str | None) -> None:
    rates = Rates()
    account = desk(rates=rates)
    order(account, US, "BUY", 10)
    next_day(account)
    next_day(account)  # the shares have settled
    waiting_buy = order(account, US, "BUY", 5, order_type="LIMIT", price="64")
    waiting_sell = order(account, US, "SELL", 4, order_type="LIMIT", price="64")
    rates.dollar = None if rate is None else D(rate)
    for side in ("BUY", "SELL"):
        refused = order(account, US, side, 1)
        assert (refused.status, refused.reason_code) == ("REJECTED", "NO_EXCHANGE_RATE")
        assert "There is no exchange rate for USD now" in (refused.reason or "")
    assert order(account, IN, "BUY", 1).status == "OPEN"
    next_day(account)
    states = {o.id: (o.status, o.reason_code) for o in account.snapshot().orders}
    assert states[waiting_buy.id] == ("CANCELLED", "NO_EXCHANGE_RATE")
    assert states[waiting_sell.id] == ("COMPLETE", None)  # it only makes the holding smaller


def test_stopping_and_loading_never_need_a_rate() -> None:
    rates = Rates()
    account = desk(rates=rates)
    order(account, US, "BUY", 10)
    next_day(account)
    worth = account.equity()
    rates.dollar = None
    again = reloaded(account)
    again._rates = None  # as in an app that has no rates at all
    assert again.set_kill_switch(True, "lunch").trading_state == "HALTED"
    assert again.equity() == worth  # by the last rate that was known
    assert again.reconcile() == []


def test_no_rates_no_dollars() -> None:
    for rates in (None, Rates(None)):
        provider = FrameProvider(frame({IN: [1500.0]}))
        with pytest.raises(ToolError, match="no exchange rate for USD"):
            PaperAccount(provider, other_cash={"USD": D(1)}, rates=rates)
    for wrong in ({"INR": D(1)}, {"EUR": D(1)}, {"USD": D("0.001")}, {"USD": D(-1)}):
        with pytest.raises(ValueError, match=r"beside rupees|whole cents"):
            PaperAccount(provider, other_cash=wrong, rates=Rates())


def test_an_account_without_rates_takes_no_us_order_at_all() -> None:
    account = desk()
    account._rates = None
    with pytest.raises(ToolError, match="takes no orders here"):
        order(account, US, "BUY", 1)


def test_a_closed_us_market_takes_no_order_whatever_the_account_has(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = desk()
    monkeypatch.delenv("US_SAMPLE_MARKET")
    with pytest.raises(ToolError, match="takes no orders here"):
        order(account, US, "BUY", 1)


def test_an_account_with_dollars_is_saved_so_that_an_older_app_refuses_it() -> None:
    account = desk()
    assert account.to_state()["version"] == CURRENCIES_VERSION != STATE_VERSION
    account.reset(D(500_000), **PERSON)  # and it stays so: its ledger still names dollars
    assert account.to_state()["version"] == CURRENCIES_VERSION
    assert desk(dollars=None).to_state()["version"] == STATE_VERSION


def test_a_preview_says_the_currency_and_changes_nothing() -> None:
    account = desk()
    before = account.to_state()
    shown = account.preview(OrderTicket(symbol=US, side="BUY", quantity=10))
    assert (shown.allowed, shown.currency) == (True, "USD")
    assert (shown.estimated_value, shown.estimated_charges) == (D("640.50"), D("0.01"))
    assert account.to_state() == before


def test_a_split_pays_its_part_of_a_share_in_dollars() -> None:
    split = ShareAction(symbol=US, ex_date=date(2026, 12, 9), ratio=1.5)
    account = desk({IN: [1500] * 4, US: [60, 60, 40, 40]}, actions=(split,))
    order(account, US, "BUY", 5)
    next_day(account)
    rupees, dollars = balance(account, "INR"), balance(account, "USD")
    next_day(account)
    assert account.snapshot().positions[0].quantity == 7
    assert balance(account, "USD")["cash"] == dollars["cash"] + 20  # half of a share at 40
    assert balance(account, "INR") == rupees
    assert (account.ledger[-1].kind, account.ledger[-1].currency) == ("SPLIT", "USD")
    assert reloaded(account).reconcile() == []


def test_a_correction_is_in_one_currency() -> None:
    account = desk()
    order(account, US, "BUY", 10)
    next_day(account)
    rupees = balance(account, "INR")
    postings = {"cash": D("1.00"), f"position:{US}": D("-1.00")}
    with pytest.raises(ValueError, match="can't correct position:NYSE:HARBYLUX"):
        account.correct(postings, **PERSON)
    with pytest.raises(ValueError, match="nothing in EUR"):
        account.correct(postings, currency="EUR", **PERSON)
    cash = balance(account, "USD")["cash"]
    account.correct(postings, currency="USD", **PERSON)
    assert balance(account, "USD")["cash"] == cash + 1
    assert balance(account, "INR") == rupees
    assert account.reconcile() == []


def test_a_reset_closes_each_currency_with_an_entry_of_its_own() -> None:
    account = desk()
    order(account, US, "BUY", 10)
    order(account, IN, "BUY", 10)
    next_day(account)
    booked = len(account.ledger)
    account.drain_events()
    shown = account.reset(D("500000.00"), other_cash={"USD": D("2000.00")}, **PERSON)
    assert [(b.currency, b.cash, b.equity, b.charges_paid) for b in shown.balances] == [
        ("INR", 500_000, 500_000, 0),
        ("USD", 2_000, 2_000, 0),
    ]
    new = account.ledger[booked:]
    assert [(e.symbol, e.currency) for e in new] == [
        (IN, "INR"),
        (US, "USD"),
        (None, "USD"),
        (None, "INR"),
    ]
    entries = [e.payload["entry"] for e in account.drain_events() if "entry" in e.payload]
    assert [Entry.from_state(e) for e in entries] == list(new)
    assert reloaded(account).reconcile() == []

    shown = account.reset(D("100.00"), **PERSON)  # no dollars asked for, so none are left
    assert [(b.currency, b.equity) for b in shown.balances] == [("INR", 100), ("USD", 0)]
    assert reloaded(account).reconcile() == []


def test_a_reset_does_not_forget_a_loss_in_dollars() -> None:
    account = desk({IN: [1500] * 4, US: [64, 64, 60, 60]})
    order(account, US, "BUY", 100)
    next_day(account)
    next_day(account)
    lost = account.day_result().loss
    assert lost == D("34160.00")
    account.reset(D("500000.00"), other_cash={"USD": D("2000.00")}, **PERSON)
    assert account.day_result().loss == lost


@pytest.mark.parametrize(
    ("where", "value", "told"),
    [
        (("purses", "USD", "cash"), "9.99", "USD cash should be"),
        (("purses", "USD", "charges"), "9.99", "USD charges should be"),
        (("purses", "USD", "realised"), "9.99", "USD realised should be"),
        (("purses", "USD", "starting_cash"), "9.99", "USD starting_cash should be 10000.00"),
        (("positions", US, "cost"), "9.99", f"{US} cost should be"),
        (("positions", US, "currency"), "INR", f"{US} currency should be USD, but is INR"),
        (("ledger", "entries", 0, "currency"), "INR", "isn't in the currency of its fill"),
    ],
)
def test_books_that_differ_in_dollars_stop_the_account(
    where: tuple[Any, ...], value: str, told: str
) -> None:
    account = desk()
    order(account, US, "BUY", 10)
    next_day(account)
    state = json.loads(json.dumps(account.to_state()))
    inside = state
    for step in where[:-1]:
        inside = inside[step]
    inside[where[-1]] = value
    again = PaperAccount.from_state(state, account.provider, clock=account._clock, rates=Rates())
    assert again.trading_state == "HALTED"
    assert any(told in str(found) for found in again.reconcile())
    if where[0] != "ledger":  # that one is where the rest is worked out from
        again.rebuild_from_ledger(**PERSON)
        assert again.reconcile() == []
        assert balance(again, "USD") == balance(account, "USD")


def test_a_purse_that_the_ledger_has_not_goes_when_the_books_are_rebuilt() -> None:
    account = desk(dollars=None)
    state = json.loads(json.dumps(account.to_state()))
    amounts = {"starting_cash": "5.00", "cash": "5.00", "realised": "0.00", "charges": "0.00"}
    state |= {"version": CURRENCIES_VERSION, "purses": {"USD": amounts | {"rate": "85.40"}}}
    again = PaperAccount.from_state(state, account.provider, clock=account._clock, rates=Rates())
    assert again.trading_state == "HALTED"
    assert again.rebuild_from_ledger(**PERSON)
    assert again.reconcile() == []
    assert balance(again, "USD")["cash"] == 0


@pytest.mark.parametrize("currency", ["INR", "USD"])
def test_a_correction_with_amounts_of_another_currency_books_nothing(currency: str) -> None:
    account = desk()
    before = account.to_state()
    other = {"INR": "USD", "USD": "INR"}[currency]
    postings = {"cash": Money("5.00", other), "charges": Money("-5.00", other)}
    with pytest.raises(CurrencyMismatch):
        account.correct(postings, currency=currency, **PERSON)
    assert account.to_state() == before
    assert account.reconcile() == []


def test_a_posting_in_the_wrong_currency_is_an_error() -> None:
    account = desk()
    order(account, IN, "BUY", 10)
    next_day(account)
    mistaken = Entry(
        sequence=account._ledger.next_sequence,
        at=account._now(),
        session=account.snapshot().as_of,
        postings={"cash": D(-1), f"position:{IN}": D(1)},
        kind="CORRECTION",
        currency="USD",
    )
    with pytest.raises(CurrencyMismatch):
        account._apply(mistaken)


steps = st.lists(
    st.tuples(
        st.sampled_from([IN, US, "BSE:INFY", "NASDAQ:COBALTYN"]),
        st.sampled_from(["BUY", "BUY", "SELL"]),
        st.integers(1, 60),
        st.sampled_from([*["MARKET", "LIMIT", "NEXT DAY"] * 4, "CANCEL", "SAVE", "RESET"]),
    ),
    min_size=20,
    max_size=40,
)
LIMITS = {IN: "1500", US: "64", "BSE:INFY": "1500", "NASDAQ:COBALTYN": "210"}


@settings(max_examples=100, deadline=None)
@given(steps, st.sampled_from([0, 3_000, 40_000]), st.data())
def test_random_orders_in_two_currencies_keep_two_sound_books(
    steps: list[tuple[str, str, int, str]], dollars: int, data: st.DataObject
) -> None:
    """After every step the books of each currency are right on their own, worked out here from the
    fills alone, and an order in one never changes the other."""
    days = 25
    walk = st.lists(st.integers(-9, 9), min_size=days, max_size=days)
    closes = {
        name: [float(base) * (100 + move) / 100 for move in data.draw(walk)]
        for name, base in LIMITS.items()
    }
    account = desk(closes, dollars=f"{dollars}.00")
    start = {"INR": D(1_000_000), "USD": D(dollars)}
    booked: list[Entry] = []
    waiting: list[str] = []
    for symbol, side, quantity, what in steps:
        if what in ("MARKET", "LIMIT"):
            price = {"order_type": "LIMIT", "price": LIMITS[symbol]}
            asked = order(account, symbol, side, quantity, **price if what == "LIMIT" else {})
            waiting += [asked.id] if asked.status == "OPEN" else []
        elif what == "CANCEL" and waiting:
            try:
                account.cancel_order(waiting.pop())
            except ToolError as error:
                assert "already" in str(error)
        elif what == "NEXT DAY":
            next_day(account)
        elif what == "SAVE":
            account = reloaded(account)
        elif what == "RESET":
            start = {"INR": D(quantity * 10_000), "USD": D(quantity * 1_000)}
            account.reset(start["INR"], other_cash={"USD": start["USD"]}, **PERSON)
            booked.clear()
        for event in account.drain_events():
            if event.type == "OrderFilled":
                booked.append(Entry.from_state(event.payload["entry"]))

        assert account.reconcile() == []
        balances, problems = account._ledger.replay()
        assert problems == []
        for currency, cash in start.items():
            assert sum(balances.of(currency).values()) == 0
            fills = [e.fill for e in booked if e.fill is not None and e.currency == currency]
            assert all(
                (":" in f.symbol and "BSE" not in f.symbol) == (currency == "USD") for f in fills
            )
            for f in fills:
                sign = 1 if f.side == "BUY" else -1
                cash -= sign * f.price * f.quantity + f.charges
            found = balance(account, currency)
            assert found["cash"] == cash >= 0
            held = [p for p in account.snapshot().positions if p.currency == currency]
            assert found["equity"] == cash + sum(p.market_value for p in held)
            assert found["charges_paid"] == sum(f.charges for f in fills)
