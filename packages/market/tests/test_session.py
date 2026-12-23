from datetime import date, time, timedelta

import pytest
from harness_market import InstrumentId, MarketCalendar, Phase
from harness_market.session import CalendarGap
from market_support import at


def test_ids_convert_between_forms() -> None:
    reliance = InstrumentId(" nse:reliance ")
    assert reliance == "NSE:RELIANCE"
    assert (reliance.exchange, reliance.symbol, reliance.suffixed()) == (
        "NSE",
        "RELIANCE",
        "RELIANCE.NS",
    )
    assert InstrumentId.from_suffixed("500325.BO") == "BSE:500325"
    for bad in ("RELIANCE", "NYSE:IBM", "NSE:", "NSE:A B"):
        with pytest.raises(ValueError):
            InstrumentId(bad)


def test_2026_holidays_come_from_the_exchange_circulars() -> None:
    calendar = MarketCalendar()
    days = list(calendar.sessions(date(2026, 1, 1), date(2026, 12, 31)))
    # 261 weekdays, less 16 holidays, plus the Sunday budget and muhurat sessions.
    assert len(days) == 261 - 16 + 2
    assert date(2026, 2, 1) in days
    assert calendar.session(date(2026, 1, 15)) is None
    assert calendar.session(date(2026, 12, 25)) is None


def test_a_year_without_a_list_is_refused() -> None:
    with pytest.raises(CalendarGap):
        MarketCalendar().session(date(2028, 1, 3))


def test_closing_auction_changes_hours_only_from_3_august_2026() -> None:
    calendar = MarketCalendar()
    before = calendar.session(date(2026, 7, 31), closing_auction=True)
    after = calendar.session(date(2026, 8, 3), closing_auction=True)
    other = calendar.session(date(2026, 8, 3))
    assert before and after and other
    assert (before.close.time(), before.auction_end) == (time(15, 30), None)
    assert after.close.time() == time(15, 15) and after.auction_end is not None
    assert after.phase(at("15:14:59", date(2026, 8, 3))) is Phase.CONTINUOUS
    assert after.phase(at("15:15:00", date(2026, 8, 3))) is Phase.CLOSING_AUCTION
    assert after.phase(at("15:36:00", date(2026, 8, 3))) is Phase.CLOSED
    assert other.phase(at("15:30:00", date(2026, 8, 3))) is Phase.CONTINUOUS
    assert other.phase(at("09:05:00", date(2026, 8, 3))) is Phase.PRE_OPEN


def test_muhurat_runs_on_a_sunday_afternoon() -> None:
    session = MarketCalendar().session(date(2026, 11, 8))
    assert session
    assert (session.open.time(), session.close.time()) == (time(14, 20), time(15, 30))


@pytest.mark.parametrize(
    ("day", "trades"),
    [
        (date(2023, 6, 28), True),  # Bakri Id moved from the 28th to the 29th
        (date(2023, 6, 29), False),
        (date(2024, 1, 20), True),  # a full Saturday session
        (date(2024, 1, 22), False),
        (date(2024, 5, 20), False),
        (date(2024, 11, 20), False),
        (date(2022, 10, 26), False),
        (date(2025, 10, 21), True),  # a holiday with a muhurat session
        (date(2026, 1, 15), False),
        (date(2026, 11, 10), False),
    ],
)
def test_days_that_circulars_changed(day: date, trades: bool) -> None:
    calendar = MarketCalendar()
    assert calendar.is_trading_day(day) is trades
    assert (calendar.session(day) is not None) is trades


@pytest.mark.parametrize(
    ("day", "opens", "closes"),
    [
        (date(2022, 10, 24), time(18, 15), time(19, 15)),
        (date(2023, 11, 12), time(18, 15), time(19, 15)),
        (date(2024, 11, 1), time(18, 0), time(19, 0)),
        (date(2025, 10, 21), time(13, 45), time(14, 45)),
        (date(2026, 11, 8), time(14, 20), time(15, 30)),
    ],
)
def test_muhurat_hours(day: date, opens: time, closes: time) -> None:
    session = MarketCalendar().session(day)
    assert session
    assert (session.open.time(), session.close.time()) == (opens, closes)
    assert session.open.utcoffset() == timedelta(hours=5, minutes=30)
    assert session.pre_open is None


@pytest.mark.parametrize(
    ("start", "n", "expected"),
    [
        # Thu 2 Apr 2026: Fri 3 is Good Friday, 4 and 5 the weekend, so Mon 6 is next.
        (date(2026, 4, 2), 1, date(2026, 4, 6)),
        (date(2026, 4, 6), -1, date(2026, 4, 2)),
        # Mon 30 Mar: Tue 31 holiday; Wed 1, Thu 2; Fri holiday, weekend; Mon 6.
        (date(2026, 3, 30), 3, date(2026, 4, 6)),
        (date(2026, 4, 4), 1, date(2026, 4, 6)),  # from a day that is shut
        (date(2025, 12, 31), 1, date(2026, 1, 1)),  # across the end of a year
        (date(2026, 1, 1), -1, date(2025, 12, 31)),
        (date(2026, 11, 6), 1, date(2026, 11, 8)),  # Sunday muhurat counts as a session
        (date(2026, 4, 6), 0, date(2026, 4, 6)),
    ],
)
def test_add_sessions(start: date, n: int, expected: date) -> None:
    assert MarketCalendar().add_sessions(start, n) == expected


def test_add_sessions_zero_needs_a_trading_day() -> None:
    with pytest.raises(ValueError, match="not a trading day"):
        MarketCalendar().add_sessions(date(2026, 4, 4), 0)


def test_an_unknown_year_raises_everywhere() -> None:
    calendar = MarketCalendar()
    assert calendar.covers(date(2027, 12, 31))
    assert not calendar.covers(date(2028, 1, 1))
    assert not calendar.covers(date(2021, 12, 31))
    for call in (
        lambda: calendar.add_sessions(date(2027, 12, 31), 1),
        lambda: calendar.add_sessions(date(2022, 1, 3), -1),
        lambda: calendar.sessions_between(date(2027, 12, 30), date(2028, 1, 2)),
        lambda: calendar.is_trading_day(date(2028, 1, 2)),  # a weekend is no exception
        lambda: calendar.is_settlement_day(date(2028, 1, 2)),
    ):
        with pytest.raises(CalendarGap):
            call()


@pytest.mark.parametrize(("exchange", "since"), [("NSE", 2022), ("BSE", 2025)])
def test_sessions_between_agrees_with_a_day_by_day_count(exchange: str, since: int) -> None:
    calendar = MarketCalendar(exchange=exchange)
    first = date(since, 1, 1)
    days = [first + timedelta(days=i) for i in range((date(2027, 12, 31) - first).days + 1)]
    open_days = [calendar.session(day) is not None for day in days]
    for start in range(0, len(days), 97):
        for length in (0, 1, 6, 45, 400):
            end = min(start + length, len(days) - 1)
            assert calendar.sessions_between(days[start], days[end]) == sum(
                open_days[start : end + 1]
            )
    assert calendar.sessions_between(days[5], days[4]) == 0


def test_settlement_days() -> None:
    calendar = MarketCalendar()
    assert calendar.is_settlement_day(date(2026, 4, 2))
    # Trading goes on, banks are shut.
    assert calendar.is_trading_day(date(2026, 4, 1))
    assert not calendar.is_settlement_day(date(2026, 4, 1))
    assert not calendar.is_settlement_day(date(2024, 9, 18))
    assert not calendar.is_settlement_day(date(2025, 9, 8))
    # Weekends and muhurat days trade but never settle.
    assert not calendar.is_settlement_day(date(2026, 2, 1))
    assert not calendar.is_settlement_day(date(2025, 10, 21))
    # No capital market settlement list could be opened for 2022.
    with pytest.raises(CalendarGap, match="settlement"):
        calendar.is_settlement_day(date(2022, 6, 1))


@pytest.mark.parametrize("exchange", ["NSE", "BSE"])
def test_2027_follows_the_exchange_lists(exchange: str) -> None:
    calendar = MarketCalendar(exchange=exchange)
    # 261 weekdays less 10 holidays. Muhurat hours for 29 October are not announced, so none.
    assert calendar.sessions_between(date(2027, 1, 1), date(2027, 12, 31)) == 251
    assert calendar.session(date(2027, 10, 29)) is None
    assert calendar.add_sessions(date(2026, 12, 31), 1) == date(2027, 1, 1)
    # Wed 14 and Thu 15 April are holidays.
    assert calendar.add_sessions(date(2027, 4, 13), 1) == date(2027, 4, 16)
    assert calendar.is_trading_day(date(2027, 4, 7))  # Gudhi Padwa: trades, doesn't settle
    assert not calendar.is_settlement_day(date(2027, 4, 7))


@pytest.mark.parametrize(
    ("day", "opens", "closes"),
    [
        (date(2025, 2, 1), time(9, 15), time(15, 30)),
        (date(2025, 10, 21), time(13, 45), time(14, 45)),
        (date(2026, 2, 1), time(9, 15), time(15, 30)),
        (date(2026, 11, 8), time(14, 20), time(15, 30)),
    ],
)
def test_bse_special_sessions(day: date, opens: time, closes: time) -> None:
    session = MarketCalendar(exchange="BSE").session(day)
    assert session
    assert (session.open.time(), session.close.time()) == (opens, closes)


def test_bse_refuses_what_it_has_no_notice_for() -> None:
    bse = MarketCalendar(exchange="BSE")
    assert bse.session(date(2026, 1, 15)) is None
    assert not bse.is_settlement_day(date(2026, 1, 15))  # added by notice 20260112-46
    assert not bse.covers(date(2024, 6, 3))
    with pytest.raises(CalendarGap, match="BSE"):
        bse.session(date(2024, 6, 3))
    with pytest.raises(CalendarGap, match="settlement"):
        bse.is_settlement_day(date(2025, 6, 2))  # the 2025 list could not be read
    with pytest.raises(ValueError, match="NYSE"):
        MarketCalendar(exchange="NYSE")
