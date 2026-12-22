"""The paper account with the charges of each trading day.

:class:`harness.paper.PaperAccount` charges one fixed set of rates. This changes only that, so
every check, fill and ledger entry is the paper account's own.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from harness.orders import Order, Side
from harness.paper import PaperAccount
from harness.risk import RiskContext

from harness_backtest.charges import charges_for, earliest_day


class DatedPaperAccount(PaperAccount):
    """Charges by :mod:`harness_backtest.charges` (NSE delivery), whatever ``costs`` says.

    Days before the table starts pay its first row, and the backtest report says so. The DP charge
    is taken once per stock per day, so a sale sent in parts pays it on the first part only.
    """

    _symbol = ""  # the stock of the order being priced

    def _context(
        self, order: Order, quote: Any, now: datetime, price: Decimal | None = None
    ) -> RiskContext:
        self._symbol = order.symbol
        return super()._context(order, quote, now, price)

    def _charges(self, side: Side, value: Decimal) -> Decimal:
        day = max(self._book.session, earliest_day())
        dp = side == "SELL" and not self._sold_today(self._symbol)
        return charges_for(day, side, value, dp=dp).total

    def _sold_today(self, symbol: str) -> bool:
        return any(
            entry.session == self._book.session
            and entry.fill is not None
            and entry.fill.side == "SELL"
            and entry.fill.symbol == symbol
            for entry in self._ledger.entries
        )
