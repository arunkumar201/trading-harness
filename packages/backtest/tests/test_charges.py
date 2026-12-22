from datetime import date
from decimal import Decimal as D

import pytest
from harness.paper import OrderTicket
from harness.testing import FrameProvider, SessionClock, frame
from harness_backtest.account import DatedPaperAccount
from harness_backtest.charges import NoRates, charges_for, rates_on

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
        (date(2023, 4, 1), "0.0000325"),
        (date(2024, 3, 31), "0.0000325"),
        (date(2024, 4, 1), "0.0000322"),
        (date(2024, 9, 30), "0.0000322"),
        (date(2024, 10, 1), "0.0000307"),
    ],
)
def test_the_rate_of_the_day_applies(day: date, rate: str) -> None:
    assert rates_on(day).exchange == D(rate)


def test_bse_has_its_own_rate_and_no_guessing_before_it() -> None:
    assert charges_for(date(2026, 1, 5), "BUY", LAKH, exchange="BSE").exchange == D("3.75")
    with pytest.raises(NoRates):
        rates_on(date(2024, 1, 1), "BSE")


@pytest.mark.parametrize(
    ("day", "buy_charges"),
    [
        # STT 100.00 + stamp 15.00 + SEBI 0.10, plus exchange and 18% GST on exchange and SEBI
        ("2024-01-02", "118.95"),  # exchange 3.25, GST 0.60
        ("2024-07-02", "118.92"),  # exchange 3.22, GST 0.60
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
