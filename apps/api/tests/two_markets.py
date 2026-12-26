"""An Indian share with closes of the test, and the made-up US shares, on a clock of the test.

The week is that of 23 November 2026. India is shut on Tuesday, New York on Thursday, and on Friday
New York closes three hours early. The closes of the made-up shares in it, which never change:

                      Fri 20   Mon 23   Tue 24   Wed 25   Fri 27
    NYSE:HARBYLUX      51.34    50.89    50.66    50.13    49.72
    INFY                1500     1510      -       1520     1525     and 1530 on Thu 26
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pandas as pd
from harness.calendar import IST
from harness.market import Panel
from harness.orders import OrderTicket, OrderView
from harness.paper import PaperAccount
from harness.testing import FrameProvider
from harness_api.core.india import IndianRules
from harness_api.core.usa import SampleRates, american_markets

IN, US = "INFY", "NYSE:HARBYLUX"
FRI20, MON, TUE, WED, THU, FRI = (date(2026, 11, day) for day in (20, 23, 24, 25, 26, 27))
CLOSES = {FRI20: 1500.0, MON: 1510.0, WED: 1520.0, THU: 1530.0, FRI: 1525.0}
D = Decimal


class SampleIndia(FrameProvider):
    """Closes that come in at 16:00 IST by the clock of the test. Made up, as all US ones are."""

    name = "synthetic"
    synthetic = True

    def __init__(self, week: Week, closes: dict[date, float]) -> None:
        super().__init__(pd.DataFrame({IN: closes.values()}, index=pd.DatetimeIndex(list(closes))))
        self._week = week

    def _panel(self) -> Panel:
        now = self._week.now.astimezone(IST)
        days = [day.date() for day in self.close.index]
        self.visible = sum(
            day < now.date() or (day == now.date() and now.hour >= 16) for day in days
        )
        return super()._panel()


class Week:
    def __init__(self, closes: dict[date, float] | None = None) -> None:
        self.now = datetime(2026, 11, 23, 12, tzinfo=IST)
        self.india = SampleIndia(self, closes or CLOSES)
        self.rules = IndianRules(assume_weekdays=True)
        self.rates = SampleRates(self.clock)

    def clock(self) -> datetime:
        return self.now

    def at(self, day: int, hour: int, minute: int = 0) -> None:
        """A time in India, in November."""
        self.now = datetime(2026, 11, day, hour, minute, tzinfo=IST)

    def options(self) -> dict[str, Any]:
        return {
            "clock": self.clock,
            "rules": self.rules,
            "rates": self.rates,
            "abroad": american_markets(self.clock),
        }

    def account(self, dollars: str = "10000.00") -> PaperAccount:
        account = PaperAccount(self.india, account_id="default-synthetic", **self.options())
        account.open_purse("USD", D(dollars), reason="The US market is open.")
        return account


def order(
    account: PaperAccount, symbol: str, quantity: int, side: str = "BUY", **more: Any
) -> OrderView:
    fields = {"symbol": symbol, "side": side, "quantity": quantity} | more
    return account.place_order(OrderTicket.model_validate(fields))


def statuses(account: PaperAccount) -> list[tuple[str, str]]:
    """Newest first."""
    return [(o.symbol, o.status) for o in account.snapshot().orders]
