from datetime import date
from pathlib import Path

import pytest
from harness.calendar import SessionCalendar
from harness_market import MarketCalendar
from harness_market.session import CALENDARS, load_calendars
from oq_core.calendar import HOLIDAYS_BY_YEAR

GOOD = """
exchange = "NSE"
year = 2026
source_title = "Trading holidays"
circular_no = "NSE/CMTR/1"
circular_date = 2025-12-12
checked_on = 2026-12-22
holidays = [{ date = 2026-01-26, name = "Republic Day" }]
special_sessions = [{ date = 2026-02-01, open = 09:15:00, close = 15:30:00, name = "Budget" }]
settlement_holidays = [{ date = 2026-04-01, name = "Bank closing" }]
"""


def load(tmp_path: Path, text: str, name: str = "nse_2026.toml") -> object:
    (tmp_path / name).write_text(text)
    return load_calendars(tmp_path)


def test_a_good_file_loads(tmp_path: Path) -> None:
    calendars = load(tmp_path, GOOD)
    assert set(calendars) == {("NSE", 2026)}  # type: ignore[call-overload]


def test_a_file_may_leave_out_only_the_settlement_list(tmp_path: Path) -> None:
    text = "\n".join(x for x in GOOD.splitlines() if not x.startswith("settlement"))
    load(tmp_path, text)
    with pytest.raises(ValueError, match="circular_no"):
        load(tmp_path, GOOD.replace('circular_no = "NSE/CMTR/1"', ""))


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("2026-01-26, name", "2026-01-25, name", "weekend"),
        ("2026-04-01, name", "2026-04-04, name", "weekend"),
        (
            '"Republic Day" }',
            '"Republic Day" }, { date = 2026-01-26, name = "Again" }',
            "twice",
        ),
        ("2026-02-01, open", "2026-02-02, open", "normal trading day"),
        ("open = 09:15:00", "open = 16:15:00", "opens after"),
        ("2026-01-26, name", "2025-12-25, name", "not in 2026"),
        ("year = 2026", "year = 2025", "file name"),
        ('exchange = "NSE"', 'exchange = "BSE"', "file name"),
        ('"NSE/CMTR/1"', '""', "circular_no"),
        ('"Republic Day"', '""', "name"),
        ("2026-01-26, name", '"2026-01-26", name', "date"),
        ("checked_on = 2026-12-22", "checked_on = 2025-12-01", "checked_on"),
        ("year = 2026", "year = 2026\nholiday = 1", "holiday"),
    ],
)
def test_a_bad_file_is_refused(tmp_path: Path, old: str, new: str, message: str) -> None:
    assert old in GOOD
    with pytest.raises(ValueError, match=message):
        load(tmp_path, GOOD.replace(old, new, 1))


def test_the_years_we_hold() -> None:
    held = {key: len(year.holidays) for key, year in CALENDARS.items()}
    assert held == {
        ("BSE", 2025): 14,
        ("BSE", 2026): 16,
        ("BSE", 2027): 10,
        ("NSE", 2022): 13,
        ("NSE", 2023): 15,
        ("NSE", 2024): 17,
        ("NSE", 2025): 14,
        ("NSE", 2026): 16,
        ("NSE", 2027): 10,
    }


def test_every_trading_holiday_is_a_settlement_holiday() -> None:
    for calendar in CALENDARS.values():
        if calendar.settlement_holidays is not None:
            assert calendar.holidays.keys() <= calendar.settlement_holidays.keys()


def test_nse_and_bse_shut_on_the_same_days() -> None:
    """Two lists typed in from two exchanges: a slip in one of them shows here."""
    for year in (2025, 2026, 2027):
        nse, bse = CALENDARS["NSE", year], CALENDARS["BSE", year]
        assert nse.holidays.keys() == bse.holidays.keys()
        assert nse.special_sessions == bse.special_sessions
        if nse.settlement_holidays is not None and bse.settlement_holidays is not None:
            assert nse.settlement_holidays.keys() == bse.settlement_holidays.keys()


def test_differences_from_the_vendored_calendar_are_the_known_ones() -> None:
    differences = {
        year: sorted(HOLIDAYS_BY_YEAR[year] ^ CALENDARS["NSE", year].holidays.keys())
        for year in HOLIDAYS_BY_YEAR
    }
    assert differences == {
        2023: [date(2023, 6, 28), date(2023, 6, 29)],
        2024: [date(2024, 1, 22), date(2024, 11, 20)],
        2025: [],
    }


def test_the_core_and_market_calendars_have_the_same_sessions() -> None:
    first, last = date(2022, 1, 1), date(2027, 12, 31)
    core = list(SessionCalendar().sessions(first, last))
    assert core == list(MarketCalendar().sessions(first, last))
