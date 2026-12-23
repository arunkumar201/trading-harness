from dataclasses import astuple, fields
from datetime import date
from decimal import Decimal as D

import pytest
from harness.paper import OrderTicket
from harness.testing import FrameProvider, SessionClock, frame
from harness_backtest.account import DatedPaperAccount
from harness_backtest.charges import (
    SCHEDULES,
    SOURCES,
    NoRates,
    Rates,
    charges_for,
    rates_on,
)
from hypothesis import given
from hypothesis import strategies as st

LAKH = D("100000")


def test_nse_buy_by_hand() -> None:
    # STT 0.1% = 100.00, exchange 0.00307% = 3.07, SEBI 10/crore = 0.10,
    # GST 18% of 3.17 = 0.5706, stamp 0.015% = 15.00
    c = charges_for(date(2026, 6, 1), "BUY", LAKH)
    assert (c.stt, c.exchange, c.sebi, c.gst, c.stamp_duty, c.dp) == (
        D("100.00"),
        D("3.07"),
        D("0.10"),
        D("0.57"),
        D("15.00"),
        D("0.00"),
    )
    assert c.total == D("118.74")


def test_nse_sell_by_hand() -> None:
    c = charges_for(date(2026, 6, 1), "SELL", LAKH)
    assert c.stamp_duty == 0
    assert c.total == D("119.08")  # 100.00 + 3.07 + 0.10 + 0.57 + 15.34
    assert charges_for(date(2026, 6, 1), "SELL", LAKH, dp=False).total == D("103.74")


def test_brokerage_is_capped_and_taxed() -> None:
    c = charges_for(
        date(2026, 6, 1), "BUY", LAKH, brokerage_rate=D("0.0003"), brokerage_cap=D("20")
    )
    assert c.brokerage == D("20.00")
    assert c.gst == D("4.17")  # 18% of 23.17


@pytest.mark.parametrize(
    ("day", "rate"),
    [
        (date(2023, 4, 1), "0.0000335"),  # 325 + 10 per crore
        (date(2024, 3, 31), "0.0000335"),
        (date(2024, 4, 1), "0.0000332"),  # 322 + 10
        (date(2024, 9, 30), "0.0000332"),
        (date(2024, 10, 1), "0.0000307"),
    ],
)
def test_the_rate_of_the_day_applies(day: date, rate: str) -> None:
    assert rates_on(day).exchange == D(rate)


def test_bse_has_its_own_rate_and_no_guessing_before_it() -> None:
    assert charges_for(date(2026, 1, 5), "BUY", LAKH, exchange="BSE").exchange == D("3.75")
    with pytest.raises(NoRates):
        rates_on(date(2022, 11, 30), "BSE")


@pytest.mark.parametrize(
    ("day", "buy_charges"),
    [
        # STT 100.00 + stamp 15.00 + SEBI 0.10, plus exchange and 18% GST on exchange and SEBI
        ("2024-01-02", "119.07"),  # exchange 3.35, GST 0.62
        ("2024-07-02", "119.04"),  # exchange 3.32, GST 0.62
        ("2025-01-02", "118.74"),  # exchange 3.07, GST 0.57
    ],
)
def test_the_account_pays_the_rates_of_its_day(day: str, buy_charges: str) -> None:
    provider = FrameProvider(frame({"A": [100.0, 100.0]}, start=day), visible=1)
    account = DatedPaperAccount(provider, 1_000_000, slippage_bps=0, clock=SessionClock(provider))
    account.place_order(OrderTicket(symbol="A", side="BUY", quantity=1000))
    provider.advance()
    assert account.snapshot().charges_paid == float(buy_charges)


def test_a_sale_in_parts_pays_the_depository_charge_once_a_day() -> None:
    prices = [100.0, 100.0, 300.0, 300.0, 300.0]
    provider = FrameProvider(frame({"A": prices}, start="2025-01-02"), visible=1)
    account = DatedPaperAccount(provider, 1_000_000, slippage_bps=0, clock=SessionClock(provider))
    account.place_order(OrderTicket(symbol="A", side="BUY", quantity=1500))
    provider.advance(2)
    bought = account.snapshot().charges_paid
    sell = OrderTicket(symbol="A", side="SELL", quantity=500)

    ids = [account.place_order(sell).id, account.place_order(sell).id]
    provider.advance()
    account.refresh()
    ids.append(account.place_order(sell).id)
    provider.advance()

    snapshot = account.snapshot()
    paid = {o.id: o.charges for o in snapshot.orders}
    first, second, next_day = (paid[i] for i in ids)
    assert first - second == pytest.approx(15.34)
    assert next_day == first  # a new day pays it again
    assert snapshot.charges_paid == pytest.approx(bought + first + second + next_day)


def test_the_worked_example_before_rounding() -> None:
    c = charges_for(date(2026, 6, 1), "BUY", 100 * D("1500.00"), rounded=False)
    assert (c.stt, c.exchange, c.sebi, c.gst, c.stamp_duty) == (
        D("150"),
        D("4.605"),
        D("0.15"),
        D("0.8559"),
        D("22.50"),
    )
    assert c.total == D("178.1109")


@pytest.mark.parametrize(
    ("day", "exchange", "side", "quantity", "price", "total"),
    [
        # STT + exchange + SEBI + 18% GST on those two + stamp duty (buy) or DP charge (sell)
        ("2026-06-01", "NSE", "BUY", 100, "1500.00", "178.12"),  # 150+4.61+0.15+0.86+22.50
        ("2026-06-01", "NSE", "SELL", 100, "1500.00", "170.96"),  # 150+4.61+0.15+0.86+15.34
        ("2026-06-01", "BSE", "BUY", 100, "1500.00", "179.32"),  # 150+5.63+0.15+1.04+22.50
        ("2026-06-01", "BSE", "SELL", 100, "1500.00", "172.16"),  # 150+5.63+0.15+1.04+15.34
        ("2026-12-31", "BSE", "SELL", 100, "1000.00", "119.88"),  # 100+3.75+0.10+0.69+15.34
        ("2027-01-01", "BSE", "BUY", 100, "1000.00", "118.66"),  # 100+3.00+0.10+0.56+15.00
        ("2023-06-01", "NSE", "BUY", 100, "1000.00", "119.07"),  # 100+3.35+0.10+0.62+15.00
        ("2024-06-03", "NSE", "SELL", 500, "500.00", "275.43"),  # 250+8.30+0.25+1.54+15.34
        ("2024-10-01", "NSE", "BUY", 8, "1543.20", "14.66"),  # 12.35+0.38+0.01+0.07+1.85
    ],
)
def test_trades_worked_by_hand(
    day: str, exchange: str, side: str, quantity: int, price: str, total: str
) -> None:
    value = quantity * D(price)
    charges = charges_for(date.fromisoformat(day), side, value, exchange=exchange)  # type: ignore[arg-type]
    assert charges.total == D(total)


@pytest.mark.parametrize("value", [100000.0, 100000, "100000"])
def test_only_decimal_money_is_taken(value: object) -> None:
    with pytest.raises(TypeError):
        charges_for(date(2026, 6, 1), "BUY", value)  # type: ignore[arg-type]


def test_a_decimal_made_from_a_float_is_refused() -> None:
    day = date(2026, 6, 1)
    price, rate, cap = 1500.45, 0.0003, 20.1  # names, so that ruff lets us build the bad Decimals
    for bad in (D(price), D(rate), D("NaN")):
        with pytest.raises(ValueError):
            charges_for(day, "BUY", bad)
    with pytest.raises(ValueError):
        charges_for(day, "BUY", LAKH, brokerage_rate=D(rate))
    with pytest.raises(ValueError):
        charges_for(day, "BUY", LAKH, brokerage_cap=D(cap))
    with pytest.raises(TypeError):
        Rates(day, exchange=rate)  # type: ignore[arg-type]


@pytest.mark.parametrize("quantity", [1, 100, 1_000_000, 10_000_000])
def test_a_value_worked_out_from_a_float_price_is_refused_at_any_size(quantity: int) -> None:
    price = 1500.45
    with pytest.raises(ValueError, match="float"):
        charges_for(date(2026, 6, 1), "BUY", quantity * D(price))
    exact = charges_for(date(2026, 6, 1), "BUY", quantity * D("1500.45"), rounded=False)
    assert exact.stt == quantity * D("1.50045")


@given(
    value=st.decimals(min_value=0, max_value=10**9, places=2),
    side=st.sampled_from(["BUY", "SELL"]),
    exchange=st.sampled_from(["NSE", "BSE"]),
    day=st.dates(date(2023, 4, 1), date(2028, 1, 1)),
    rounded=st.booleans(),
)
def test_the_parts_add_up_to_the_total(
    value: D, side: str, exchange: str, day: date, rounded: bool
) -> None:
    charges = charges_for(
        day,
        side,  # type: ignore[arg-type]
        value,
        exchange=exchange,  # type: ignore[arg-type]
        brokerage_rate=D("0.0003"),
        rounded=rounded,
    )
    assert charges.total == sum(astuple(charges), D(0))


def test_every_rate_has_a_source_and_rows_do_not_overlap() -> None:
    for rows in SCHEDULES.values():
        starts = [r.valid_from for r in rows]
        assert starts == sorted(set(starts))
        assert all(r.exchange_source and r.exchange_source.url for r in rows)
    shared = {f.name for f in fields(Rates)} - {"valid_from", "exchange", "exchange_source"}
    assert set(SOURCES) == shared | {"rounding"}
    assert all(s.url and s.checked_on for s in SOURCES.values())
    assert not SOURCES["rounding"].confirmed
    assert not SOURCES["dp_per_sell"].confirmed
