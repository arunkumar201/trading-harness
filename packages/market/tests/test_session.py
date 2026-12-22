from datetime import date, time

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
        MarketCalendar().session(date(2027, 1, 4))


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
