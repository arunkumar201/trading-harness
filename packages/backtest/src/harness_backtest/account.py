"""The paper account with the charges and price bands of each trading day.

:class:`harness.paper.PaperAccount` charges one fixed set of rates and uses one band per stock.
This adds the dated ones, so every check, fill and ledger entry is still the paper account's own.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from harness.orders import Order, Side
from harness.paper import PaperAccount
from harness.risk import RiskContext

from harness_backtest.bands import PriceBands
from harness_backtest.charges import broker_charges


class DatedPaperAccount(PaperAccount):
    """Charges by :mod:`harness_backtest.charges` (NSE delivery). ``costs`` only decides the
    brokerage on top of them, and ``zero`` leaves out everything.

    Days before the table starts pay its first row, and the backtest report says so. The DP charge
    is taken once per stock per day, so a sale sent in parts pays it on the first part only.

    An order does not fill while ``bands`` has the stock locked at its limit. The paper account's
    own band still applies too. Set ``bands`` again after ``from_state``.
    """

    bands: PriceBands
    _symbol = ""  # the stock of the order being priced

    def __init__(self, *args: Any, bands: PriceBands | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.bands = bands or PriceBands()

    def _fill_price(self, order: Order, last: Decimal, previous: Decimal | None) -> Decimal | None:
        day = self._book.session
        if previous is not None and self.bands.locked(
            order.symbol, day, order.side, last, previous
        ):
            return None
        return super()._fill_price(order, last, previous)

    def _context(self, order: Order, *args: Any, **kwargs: Any) -> RiskContext:
        self._symbol = order.symbol
        return super()._context(order, *args, **kwargs)

    def _charges(self, side: Side, value: Decimal) -> Decimal:
        dp = side == "SELL" and not self._sold_today(self._symbol)
        return broker_charges(self._book.session, side, value, self.costs, dp=dp).total

    def _sold_today(self, symbol: str) -> bool:
        return any(
            entry.session == self._book.session
            and entry.fill is not None
            and entry.fill.side == "SELL"
            and entry.fill.symbol == symbol
            for entry in self._ledger.entries
        )
