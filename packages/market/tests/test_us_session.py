"""The US market's days and hours, against dates checked by hand."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from harness.domain import InstrumentId
from harness.markets import get_market
from harness.sample import UsSampleMarket
from harness_market import MarketCalendar
from harness_market.session import CALENDARS, US_CALENDARS, CalendarGap, load_calendars

US = ("NYSE", "NASDAQ")
CLOSED_2026 = [
    date(2026, month, day)
    for month, day in (
        (1, 1), (1, 19), (2, 16), (4, 3), (5, 25), (6, 19), (7, 3), (9, 7), (11, 26), (12, 25)
    )
]  # fmt: skip

CLOSED_2027 = [
    date(2027, month, day)
    for month, day in (
        (1, 1), (1, 18), (2, 15), (3, 26), (5, 31), (6, 18), (7, 5), (9, 6), (11, 25), (12, 24)
    )
]  # fmt: skip


@pytest.fixture(autouse=True)
def us_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")


def opening(exchange: str, day: date) -> str:
    session = MarketCalendar(exchange=exchange).session(day)
    assert session
    return f"{session.open.astimezone(UTC):%H:%M}"


@pytest.mark.parametrize("exchange", US)
@pytest.mark.parametrize(
    ("day", "opens"),
    [
        (date(2026, 1, 15), "14:30"),
        (date(2026, 7, 15), "13:30"),
        # New York changes on Sunday 8 March and Sunday 1 November. London and most of Europe change
        # on 29 March and 25 October, and India never does.
        (date(2026, 3, 6), "14:30"),
        (date(2026, 3, 9), "13:30"),
        (date(2026, 3, 30), "13:30"),
        (date(2026, 10, 26), "13:30"),
        (date(2026, 10, 30), "13:30"),
        (date(2026, 11, 2), "14:30"),
    ],
)
def test_the_opening_follows_new_york_summer_time(exchange: str, day: date, opens: str) -> None:
    assert opening(exchange, day) == opens


@pytest.mark.parametrize("exchange", ["NSE", "BSE", *US])
def test_a_normal_day_has_the_hours_of_the_market_record(exchange: str) -> None:
    session = MarketCalendar(exchange=exchange).session(date(2026, 12, 23))
    market = get_market(exchange)
    assert session
    assert (session.open.time(), session.close.time()) == (market.opens, market.closes)
    assert session.open.tzinfo == session.close.tzinfo == market.time_zone


def test_the_indian_opening_never_moves() -> None:
    for day in (date(2026, 1, 16), date(2026, 3, 9), date(2026, 7, 15), date(2026, 11, 2)):
        assert opening("NSE", day) == "03:45"


@pytest.mark.parametrize("exchange", US)
def test_every_trading_day_of_2026(exchange: str) -> None:
    days = set(MarketCalendar(exchange=exchange).sessions(date(2026, 1, 1), date(2026, 12, 31)))
    year = [date(2026, 1, 1) + timedelta(days=n) for n in range(365)]
    assert [d for d in year if d.weekday() < 5 and d not in days] == CLOSED_2026
    assert len(days) == 251
    assert all(d.weekday() < 5 for d in days)


def test_every_trading_day_of_2027_in_new_york() -> None:
    """Three holidays fall on a weekend that year and move to a Friday or a Monday."""
    days = set(MarketCalendar(exchange="NYSE").sessions(date(2027, 1, 1), date(2027, 12, 31)))
    year = [date(2027, 1, 1) + timedelta(days=n) for n in range(365)]
    assert [d for d in year if d.weekday() < 5 and d not in days] == CLOSED_2027
    assert len(days) == 251


def test_there_is_no_us_calendar_while_the_market_is_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("US_SAMPLE_MARKET")
    for exchange in US:
        with pytest.raises(ValueError, match="Unknown exchange"):
            MarketCalendar(exchange=exchange)


def test_a_holiday_shuts_only_its_own_country() -> None:
    nse, nyse = MarketCalendar(), MarketCalendar(exchange="NYSE")
    thanksgiving, republic_day = date(2026, 11, 26), date(2026, 1, 26)
    assert nse.is_trading_day(thanksgiving) and not nyse.is_trading_day(thanksgiving)
    assert nyse.is_trading_day(republic_day) and not nse.is_trading_day(republic_day)
    budget_sunday = date(2026, 2, 1)
    assert nse.is_trading_day(budget_sunday) and not nyse.is_trading_day(budget_sunday)


@pytest.mark.parametrize(
    ("exchange", "day"),
    [
        *((e, d) for e in US for d in (date(2026, 11, 27), date(2026, 12, 24))),
        ("NYSE", date(2027, 11, 26)),
    ],
)
def test_a_short_day_closes_at_one_in_new_york(exchange: str, day: date) -> None:
    calendar = MarketCalendar(exchange=exchange)
    session = calendar.session(day)
    assert session
    assert session.close == datetime(day.year, day.month, day.day, 18, tzinfo=UTC)
    assert not calendar.finished(day, session.close - timedelta(seconds=1))
    assert calendar.finished(day, session.close)


def test_a_normal_day_closes_at_four_even_when_the_indian_auction_is_asked_for() -> None:
    session = MarketCalendar(exchange="NYSE").session(date(2026, 12, 23), closing_auction=True)
    assert session
    assert session.close == datetime(2026, 12, 23, 21, tzinfo=UTC)
    assert (session.pre_open, session.auction_end) == (None, None)


@pytest.mark.parametrize(
    ("exchange", "day"),
    [
        ("NYSE", date(2025, 6, 2)),
        ("NYSE", date(2028, 1, 3)),
        ("NASDAQ", date(2025, 6, 2)),
        ("NASDAQ", date(2027, 1, 4)),
    ],
)
def test_a_year_without_a_list_is_an_error(exchange: str, day: date) -> None:
    calendar = MarketCalendar(exchange=exchange)
    for ask in (calendar.session, calendar.is_trading_day, calendar.is_settlement_day):
        with pytest.raises(CalendarGap, match=exchange):
            ask(day)
    with pytest.raises(CalendarGap):
        calendar.finished(day, datetime(2029, 1, 1, tzinfo=UTC))


def test_a_trade_settles_on_the_next_trading_day() -> None:
    nyse = MarketCalendar(exchange="NYSE")
    assert nyse.add_sessions(date(2026, 4, 2), 1) == date(2026, 4, 6)
    assert nyse.add_sessions(date(2026, 12, 31), 1) == date(2027, 1, 4)


def test_the_us_lists_stay_apart_from_the_indian_ones() -> None:
    assert US_CALENDARS.keys() == {("NYSE", 2026), ("NYSE", 2027), ("NASDAQ", 2026)}
    assert not US_CALENDARS.keys() & CALENDARS.keys()
    assert all(not year.short_days for year in CALENDARS.values())


@pytest.mark.parametrize(
    ("short", "message"),
    [
        ("{ date = 2026-12-25, close = 13:00:00, name = 'x' }", "not a trading day"),
        ("{ date = 2026-12-26, close = 13:00:00, name = 'x' }", "not a trading day"),
        ("{ date = 2026-12-24, close = 16:00:00, name = 'x' }", "close early"),
        ("{ date = 2026-12-24, name = 'x' }", "close is missing"),
    ],
)
def test_a_doubtful_short_day_is_refused(tmp_path: Path, short: str, message: str) -> None:
    (tmp_path / "nyse_2026.toml").write_text(
        f"""
exchange = "NYSE"
year = 2026
source_title = "Holidays"
circular_no = "1"
circular_date = 2025-12-23
checked_on = 2026-12-24
holidays = [{{ date = 2026-12-25, name = "Christmas Day" }}]
special_sessions = []
short_days = [{short}]
"""
    )
    with pytest.raises(ValueError, match=message):
        load_calendars(tmp_path)


def sample(end: date = date(2026, 12, 24)) -> UsSampleMarket:
    return UsSampleMarket({e: MarketCalendar(exchange=e) for e in US}, end)


def test_the_us_sample_is_empty_while_the_market_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    names = [InstrumentId(i.symbol) for i in sample().instruments()]
    assert names
    closed = sample()
    monkeypatch.delenv("US_SAMPLE_MARKET")
    assert closed.instruments() == []
    assert closed.daily(names, date(2026, 1, 1), date(2026, 12, 31)) == []


def test_us_sample_prices() -> None:
    market = sample()
    listed = market.instruments()
    assert {i.exchange for i in listed} == set(US)
    assert all(i.name.endswith("(sample)") for i in listed)
    assert market.synthetic and market.meta().synthetic
    names = [InstrumentId(i.symbol) for i in listed]
    start, end = date(2026, 1, 1), date(2026, 12, 31)
    bars = market.daily(names, start, end)
    # 251 trading days, less the four after 24 December.
    assert len(bars) == len(names) * (251 - 4)
    for bar in bars:
        assert bar.provider == "sample"
        assert bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
        assert all(p % Decimal("0.01") == 0 for p in (bar.open, bar.high, bar.low, bar.close))
    assert bars == sample().daily(names, start, end)
    # A past day keeps its price when a later one is added.
    june = sample(date(2026, 6, 30)).daily(names, start, end)
    assert june == [b for b in bars if b.start.date() <= date(2026, 6, 30)]
