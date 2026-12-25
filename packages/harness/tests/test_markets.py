from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest
from harness.calendar import IST, SessionCalendar, close_of, open_of
from harness.domain import EXCHANGES, InstrumentId
from harness.markets import MARKETS, get_market, market_of


@pytest.mark.parametrize(
    ("instrument", "code", "name"),
    [
        ("NSE:RELIANCE", "NSE", "National Stock Exchange of India"),
        ("BSE:500325", "BSE", "BSE (Bombay Stock Exchange)"),
    ],
)
def test_an_instrument_knows_its_market(instrument: str, code: str, name: str) -> None:
    market = market_of(instrument)
    assert market is market_of(InstrumentId(instrument)) is get_market(code)
    assert (market.code, market.name, market.country) == (code, name, "IN")
    assert market.currency == "INR"
    assert market.time_zone == ZoneInfo("Asia/Kolkata")
    assert (market.opens, market.closes) == (time(9, 15), time(15, 30))
    assert market.settlement_days == 1
    assert not market.real_prices_allowed


@pytest.mark.parametrize("code", ["NYSE", "", "NSE:RELIANCE"])
def test_an_unknown_market_is_refused(code: str) -> None:
    with pytest.raises(ValueError, match="no market with the code"):
        get_market(code)


@pytest.mark.parametrize("instrument", ["NYSE:AAPL", "RELIANCE", ""])
def test_an_instrument_of_no_known_market_never_becomes_indian(instrument: str) -> None:
    with pytest.raises(ValueError, match="instrument id looks like"):
        market_of(instrument)


def test_every_exchange_an_instrument_can_name_has_a_market() -> None:
    assert tuple(MARKETS) == EXCHANGES
    assert all(market.code == code for code, market in MARKETS.items())


@pytest.mark.parametrize("code", EXCHANGES)
def test_the_hours_agree_with_the_calendar(code: str) -> None:
    market = get_market(code)
    day = date(2026, 12, 24)
    opens = datetime.combine(day, market.opens, market.time_zone)
    closes = datetime.combine(day, market.closes, market.time_zone)
    assert market.time_zone == IST
    assert (opens, closes) == (open_of(day), close_of(day))
    assert SessionCalendar().is_market_open(opens)
    assert not SessionCalendar().is_market_open(closes)
