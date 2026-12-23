"""A time without a zone is refused wherever a price carries one."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest
from harness.calendar import IST
from harness.ports import TradingCalendar
from harness_market import InstrumentId, MarketCalendar, Phase, Quote, TimeBar

NAIVE = datetime(2026, 12, 22, 10, 0)
AWARE = NAIVE.replace(tzinfo=IST)
ID = InstrumentId.of("ZELQORA")
ONE = Decimal("1")


@pytest.mark.parametrize(("exchange_ts", "received_ts"), [(NAIVE, AWARE), (AWARE, NAIVE)])
def test_a_quote_refuses_a_time_without_a_zone(
    exchange_ts: datetime, received_ts: datetime
) -> None:
    with pytest.raises(ValueError, match="time zone"):
        Quote(ID, ONE, exchange_ts, received_ts, Phase.CONTINUOUS, "sample", 0)


def test_a_bar_refuses_a_time_without_a_zone() -> None:
    with pytest.raises(ValueError, match="time zone"):
        TimeBar(ID, "1m", NAIVE, ONE, ONE, ONE, ONE, 0, "sample")


def test_the_market_calendar_is_a_trading_calendar() -> None:
    calendar: TradingCalendar = MarketCalendar()
    assert calendar.covers(AWARE.date())
