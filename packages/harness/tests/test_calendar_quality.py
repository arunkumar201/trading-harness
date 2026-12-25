from __future__ import annotations

from datetime import date, datetime, time

import pytest
from harness.calendar import IST, CalendarGap, SessionCalendar, close_of, open_of, sample_calendar
from harness.market import Bar
from harness.quality import check_bars


def test_known_year_uses_the_holiday_list() -> None:
    calendar = SessionCalendar()
    assert not calendar.is_session(date(2025, 8, 15))
    assert calendar.next_session(date(2025, 8, 14)) == date(2025, 8, 18)
    assert calendar.previous_session(date(2025, 8, 18)) == date(2025, 8, 14)
    assert calendar.session_count(date(2025, 8, 11), date(2025, 8, 18)) == 5


def test_2026_uses_the_exchange_list() -> None:
    calendar = SessionCalendar()
    assert not calendar.is_session(date(2026, 1, 15))  # added by a later circular
    assert not calendar.is_session(date(2026, 1, 26))
    assert calendar.next_session(date(2026, 12, 24)) == date(2026, 12, 28)
    assert (
        calendar.session_count(date(2026, 1, 1), date(2026, 12, 31)) == 261 - 16 + 2
    )  # and two Sundays


def test_2027_uses_the_exchange_list() -> None:
    calendar = SessionCalendar()
    assert not calendar.is_session(date(2027, 3, 22))
    assert not calendar.is_session(date(2027, 10, 29))  # muhurat, with no hours announced yet
    assert calendar.next_session(date(2027, 4, 13)) == date(2027, 4, 16)
    assert calendar.session_count(date(2027, 1, 1), date(2027, 12, 31)) == 261 - 10


@pytest.mark.parametrize(
    ("day", "trades"),
    [
        (date(2022, 1, 26), False),
        (date(2022, 10, 26), False),
        (date(2023, 6, 28), True),  # Bakri Id moved from the 28th to the 29th
        (date(2023, 6, 29), False),
        (date(2024, 1, 20), True),  # a full Saturday session
        (date(2024, 1, 22), False),
        (date(2024, 11, 20), False),
        (date(2026, 2, 1), True),  # the Budget, on a Sunday
        (date(2026, 11, 8), True),  # muhurat, on a Sunday
        (date(2026, 11, 7), False),
    ],
)
def test_past_days_match_the_exchange_circulars(day: date, trades: bool) -> None:
    assert SessionCalendar().is_session(day) is trades


def test_a_special_session_has_its_own_hours() -> None:
    muhurat = date(2026, 11, 8)
    assert open_of(muhurat).astimezone(IST).time() == time(14, 20)
    assert close_of(muhurat).astimezone(IST).time() == time(15, 30)
    calendar = SessionCalendar()
    assert not calendar.is_market_open(datetime(2026, 11, 8, 14, 19, tzinfo=IST))
    assert calendar.is_market_open(datetime(2026, 11, 8, 14, 20, tzinfo=IST))
    evening = date(2023, 11, 12)  # 18:15 to 19:15
    assert calendar.last_completed_session(datetime(2023, 11, 12, 19, 14, tzinfo=IST)) == date(
        2023, 11, 10
    )
    assert calendar.last_completed_session(datetime(2023, 11, 12, 19, 15, tzinfo=IST)) == evening


def test_unlisted_year_is_refused_not_guessed() -> None:
    calendar = SessionCalendar()
    with pytest.raises(CalendarGap, match="2028"):
        calendar.is_session(date(2028, 3, 2))
    with pytest.raises(CalendarGap):
        calendar.next_session(date(2027, 12, 31))


def test_unlisted_year_can_be_supplied_or_assumed() -> None:
    day = date(2028, 3, 2)
    assert SessionCalendar(assume_weekdays=True).is_session(day)
    assert not SessionCalendar({2028: frozenset({day})}).is_session(day)


def test_made_up_prices_keep_the_days_they_began_with() -> None:
    days = sample_calendar()
    assert days.is_session(date(2022, 1, 26)) and days.is_session(date(2024, 1, 22))
    assert not days.is_session(date(2026, 2, 1))
    assert days.is_session(date(2030, 1, 1))  # a year without a list


def test_last_completed_session_waits_for_the_close() -> None:
    calendar = SessionCalendar()
    tuesday = date(2025, 6, 10)
    before = datetime(2025, 6, 10, 15, 29, tzinfo=IST)
    after = datetime(2025, 6, 10, 15, 30, tzinfo=IST)
    assert calendar.last_completed_session(before) == date(2025, 6, 9)
    assert calendar.last_completed_session(after) == tuesday
    assert calendar.is_market_open(before)
    assert not calendar.is_market_open(after)
    with pytest.raises(ValueError, match="time zone"):
        calendar.is_market_open(datetime(2025, 6, 10))


def bar(day: date, close: float = 100, **changes: float) -> Bar:
    values = {"open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 10}
    return Bar(date=day, **{**values, **changes})


def test_clean_bars_have_no_issues() -> None:
    bars = [bar(date(2025, 6, d), 100 + d) for d in (9, 10, 11, 12, 13)]
    assert check_bars(bars, SessionCalendar()) == []
    assert check_bars([]) == []


def test_each_problem_is_found() -> None:
    bars = [
        bar(date(2025, 6, 9), 100),
        bar(date(2025, 6, 11), 101, high=50),
        bar(date(2025, 6, 12), 102, volume=0),
        bar(date(2025, 6, 13), 150),
    ]
    found = {(i.kind, i.date.day) for i in check_bars(bars, SessionCalendar())}
    assert found == {("missing_session", 10), ("bad_ohlc", 11), ("zero_volume", 12), ("jump", 13)}


def test_nan_price_is_bad_ohlc() -> None:
    issues = check_bars([bar(date(2025, 6, 9), 100, open=float("nan"))])
    assert [i.kind for i in issues] == ["bad_ohlc"]


def test_stale_by_repeat_and_by_age() -> None:
    bars = [bar(date(2025, 6, d), 100) for d in (9, 10, 11, 12, 13)]
    assert [i.kind for i in check_bars(bars)] == ["stale"]
    assert [i.kind for i in check_bars(bars[:1], as_of=date(2025, 6, 13))] == ["stale"]


def test_year_without_a_list_is_reported_once() -> None:
    bars = [bar(date(2027, 12, 31), 100), bar(date(2028, 1, 3), 101), bar(date(2028, 1, 10), 102)]
    issues = check_bars(bars, SessionCalendar())
    assert len(issues) == 1
    assert "Not checked for 2028" in issues[0].detail
