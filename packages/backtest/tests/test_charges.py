from datetime import date
from decimal import Decimal as D

import pytest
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
