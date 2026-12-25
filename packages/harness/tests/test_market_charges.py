"""Each trade pays the charges of its own market and day, or stops. It is never free by mistake."""

from __future__ import annotations

from dataclasses import fields
from datetime import date, timedelta
from decimal import Decimal

import pytest
from harness.charges import Charges, NoRates, broker_charges, charges_on, rates_on
from harness.domain import ChargeableTrade, InstrumentId, Money, Price, Quantity, Side
from harness.orders import OrderTicket
from harness.paper import PaperAccount
from harness.research import BacktestSpec, dated_costs, run_backtest
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import ToolError
from harness.us_charges import FEES, FIRST_DAY, LAST_DAY, TAF

INDIAN_ITEMS = {f.name for f in fields(Charges)}


@pytest.fixture(autouse=True)
def us_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")


def trade(
    day: str, side: Side, quantity: int, price: str, name: str = "NYSE:HARBYLUX"
) -> ChargeableTrade:
    return ChargeableTrade(
        day=date.fromisoformat(day),
        instrument_id=InstrumentId(name),
        side=side,
        quantity=Quantity(quantity),
        price=Price(price),
    )


# --- the US -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "side", "quantity", "price", "sec_fee", "taf", "cat_fee", "total"),
    [
        # A buy pays the audit trail alone: 100 x 0.000003 = 0.0003, up to a cent.
        ("2026-12-23", "BUY", 100, "190.00", "0.00", "0.00", "0.01", "0.01"),
        # 21,050 x 8.00 per million = 0.1684, and 250 x 0.000145 = 0.03625. No audit trail fee yet.
        ("2023-06-15", "SELL", 250, "84.20", "0.17", "0.04", "0.00", "0.21"),
        # 750,000 x 27.80 per million = 20.85. 60,000 x 0.000166 = 9.96, over the cap of 8.30.
        # 60,000 x (0.000035 + 0.000013) = 2.88.
        ("2024-11-15", "SELL", 60_000, "12.50", "20.85", "8.30", "2.88", "32.03"),
        # 45,000 x 20.60 per million = 0.927, 1,000 x 0.000195 = 0.195, 1,000 x 0.000003 = 0.003.
        ("2026-06-10", "SELL", 1_000, "45.00", "0.93", "0.20", "0.01", "1.14"),
        # 1,250 x 8.00 per million is 0.01 exactly, so it stays a cent. 125 x 0.000145 = 0.018125.
        ("2023-06-15", "SELL", 125, "10.00", "0.01", "0.02", "0.00", "0.03"),
        # One cent dearer: 1,251.25 x 8.00 per million = 0.01001, which goes up to two.
        ("2023-06-15", "SELL", 125, "10.01", "0.02", "0.02", "0.00", "0.04"),
    ],
)
def test_us_trades_worked_by_hand(
    day: str,
    side: Side,
    quantity: int,
    price: str,
    sec_fee: str,
    taf: str,
    cat_fee: str,
    total: str,
) -> None:
    for name in ("NYSE:HARBYLUX", "NASDAQ:COBALTYN"):
        charges = charges_on(trade(day, side, quantity, price, name))
        assert charges.items == {
            "broker_fee": Money("0", "USD"),
            "sec_fee": Money(sec_fee, "USD"),
            "taf": Money(taf, "USD"),
            "cat_fee": Money(cat_fee, "USD"),
        }
        assert charges.total == Money(total, "USD")


@pytest.mark.parametrize(
    ("day", "total"),
    [
        # 1,000 shares sold at 45.00, on both sides of each day on which a rate changed.
        ("2023-04-03", "0.51"),  # 0.36 + 0.15
        ("2023-12-29", "0.51"),
        ("2024-01-02", "0.53"),  # 0.36 + 0.17
        ("2024-05-21", "0.53"),
        ("2024-05-22", "1.43"),  # 1.26 + 0.17
        ("2024-08-30", "1.43"),
        ("2024-09-03", "1.47"),  # 1.26 + 0.17 + 0.04
        ("2024-10-01", "1.48"),  # 1.26 + 0.17 + 0.05
        ("2025-01-02", "1.47"),  # 1.26 + 0.17 + 0.04
        ("2025-05-13", "1.47"),
        ("2025-05-14", "0.21"),  # 0 + 0.17 + 0.04
        ("2025-07-01", "0.20"),  # 0 + 0.17 + 0.03
        ("2025-11-28", "0.20"),
        ("2025-12-01", "0.17"),
        ("2026-01-02", "0.20"),
        ("2026-04-02", "0.20"),
        ("2026-04-06", "1.13"),  # 0.93 + 0.20
        ("2026-05-01", "1.14"),  # 0.93 + 0.20 + 0.01
        ("2026-09-30", "1.14"),
        ("2026-10-01", "0.94"),  # 0.93 + 0 + 0.01
        ("2026-12-31", "0.94"),
    ],
)
def test_the_us_rates_of_the_day_apply(day: str, total: str) -> None:
    assert charges_on(trade(day, "SELL", 1_000, "45.00")).total == Money(total, "USD")


def test_a_us_trade_has_no_indian_item() -> None:
    for side in ("BUY", "SELL"):
        charges = charges_on(trade("2026-06-10", side, 1_000, "45.00"))
        assert not charges.items.keys() & INDIAN_ITEMS
        assert charges.dp == 0


def test_the_us_brokers_fee_can_be_set() -> None:
    sale = trade("2026-06-10", "SELL", 1_000, "45.00")
    charges = charges_on(sale, us_broker_fee=Money("4.95", "USD"))
    assert (charges.items["broker_fee"], charges.total) == (
        Money("4.95", "USD"),
        Money("6.09", "USD"),
    )
    with pytest.raises(ValueError, match="negative"):
        charges_on(sale, us_broker_fee=Money("-1", "USD"))
    with pytest.raises(ValueError, match="one currency"):
        charges_on(sale, us_broker_fee=Money("4.95"))  # rupees


def test_every_us_rate_has_an_official_source_and_the_day_it_was_checked() -> None:
    official = ("https://www.finra.org/", "https://www.sec.gov/", "https://www.catnmsplan.com/")
    for rows in FEES:
        starts = [row.valid_from for row in rows]
        assert starts == sorted(set(starts))
        for row in rows:
            assert row.source.url.startswith(official) and row.source.confirmed
            assert row.valid_from < LAST_DAY and row.source.checked_on == date(2026, 12, 25)
    assert all(row.most is not None for row in TAF)


# --- India --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "name", "side", "quantity", "price", "total"),
    [
        # Worked by hand in packages/backtest/tests/test_charges.py.
        ("2026-06-01", "NSE:INFY", "BUY", 100, "1500.00", "178.12"),
        ("2026-06-01", "NSE:INFY", "SELL", 100, "1500.00", "170.96"),
        ("2026-06-01", "BSE:INFY", "BUY", 100, "1500.00", "179.32"),
        ("2026-06-01", "BSE:INFY", "SELL", 100, "1500.00", "172.16"),
        ("2023-06-01", "NSE:INFY", "BUY", 100, "1000.00", "119.07"),
        ("2027-01-01", "BSE:INFY", "BUY", 100, "1000.00", "118.66"),
    ],
)
def test_an_indian_trade_costs_what_it_did(
    day: str, name: str, side: Side, quantity: int, price: str, total: str
) -> None:
    charges = charges_on(trade(day, side, quantity, price, name))
    assert charges.total == Money(total)
    assert charges.items.keys() == INDIAN_ITEMS
    assert charges.dp == (Money("15.34") if side == "SELL" else 0)


# --- no table -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "day", "why"),
    [
        ("NSE:INFY", date(2023, 3, 31), "No NSE charge rates for 2023-03-31.*starts on 2023-04-01"),
        ("BSE:INFY", date(2022, 11, 30), "No BSE charge rates for 2022-11-30.*on 2022-12-01"),
        ("NYSE:HARBYLUX", FIRST_DAY - timedelta(days=1), "No NYSE charge rates for 2023-03-31"),
        ("NASDAQ:COBALTYN", LAST_DAY + timedelta(days=1), "2027-01-01.*2023-04-01 to 2026-12-31"),
    ],
)
def test_a_day_without_a_table_stops_the_trade(name: str, day: date, why: str) -> None:
    for side in ("BUY", "SELL"):
        with pytest.raises(NoRates, match=why):
            charges_on(trade(day.isoformat(), side, 10, "100", name))


def test_a_market_without_a_table_stops_the_trade() -> None:
    # No such id can be made in the app: InstrumentId refuses an exchange it doesn't know.
    sale = trade("2026-06-10", "SELL", 10, "100").model_copy(
        update={"instrument_id": str.__new__(InstrumentId, "LSE:MADEUP")}
    )
    with pytest.raises(NoRates, match="There are no charge rates for LSE"):
        charges_on(sale)


def test_a_paper_account_refuses_an_order_on_a_day_without_rates_and_books_nothing() -> None:
    prices = FrameProvider(frame({"A": [100.0, 100.0]}, start="2023-03-30"), visible=1)
    account = PaperAccount(prices, clock=SessionClock(prices))
    before = account.to_state()
    ticket = OrderTicket(symbol="A", side="BUY", quantity=10)
    for ask in (account.place_order, account.preview):
        with pytest.raises(NoRates, match="No NSE charge rates for 2023-03-30"):
            ask(ticket)
    assert account.to_state() == before
    prices.advance()
    assert account.snapshot().orders == [] and account.snapshot().charges_paid == 0


def test_only_an_account_with_no_charges_can_trade_before_the_table() -> None:
    early = date(2020, 1, 1)
    assert broker_charges(early, "BUY", Decimal(1000), "zero").total == 0
    with pytest.raises(NoRates):
        broker_charges(early, "BUY", Decimal(1000), "full_service")
    with pytest.raises(NoRates):
        rates_on(early)


# --- the quick backtest ---------------------------------------------------------------------------

SPEC = BacktestSpec(strategy="equal_weight", rebalance_days=5)
FLAT = {"A": [100.0] * 60, "B": [50.0] * 60}


def test_a_quick_backtest_starts_on_the_first_day_with_rates_and_says_so() -> None:
    # 1 April 2023 was a Saturday.
    provider = FrameProvider(frame(FLAT, start="2023-03-01"))
    report = run_backtest(provider, SPEC)
    assert report.equity[0].date == date(2023, 4, 3)
    said = "There are no charge rates before 2023-04-01, so trading starts on 2023-04-03."
    assert said in report.warnings
    asked = run_backtest(provider, SPEC.model_copy(update={"start": date(2023, 3, 6)}))
    assert [w for w in asked.warnings if "trading starts" in w.lower()] == [said]

    free = run_backtest(provider, SPEC.model_copy(update={"costs": "zero"}))
    assert free.equity[0].date == date(2023, 3, 2)
    later = run_backtest(FrameProvider(frame(FLAT)), SPEC)
    for other in (free, later):
        assert not any("no charge rates" in w for w in other.warnings)


def test_a_quick_backtest_with_no_rates_at_all_is_refused() -> None:
    with pytest.raises(NoRates, match="starts on 2023-04-01"):
        run_backtest(FrameProvider(frame(FLAT, start="2022-01-03")), SPEC)
    with pytest.raises(NoRates):
        dated_costs("zerodha")(date(2022, 1, 3), *(2 * [frame({"A": [1.0]}).to_numpy()[0]]))
    short = FrameProvider(frame(FLAT, start="2023-01-20"))  # it ends 11 sessions after the start
    with pytest.raises(ToolError, match="from 2023-04-01 on, and no charge rates before"):
        run_backtest(short, SPEC)


def test_a_quick_backtest_never_takes_indian_charges_from_a_us_share() -> None:
    prices = {"NYSE:HARBYLUX": [64.0] * 60, "NASDAQ:COBALTYN": [214.0] * 60}
    with pytest.raises(NoRates, match="can't test a US share"):
        run_backtest(FrameProvider(frame(prices)), SPEC)
