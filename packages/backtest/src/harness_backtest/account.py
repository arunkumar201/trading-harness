"""The paper account with the charges of each trading day.

:class:`harness.paper.PaperAccount` charges one fixed set of rates. This overrides only that, so
every check, fill and ledger entry is the paper account's own.
"""

from __future__ import annotations

from decimal import Decimal

from harness.orders import Side
from harness.paper import PaperAccount

from harness_backtest.charges import charges_for, earliest_day


class DatedPaperAccount(PaperAccount):
    """Charges by :mod:`harness_backtest.charges` (NSE delivery), whatever ``costs`` says.

    Days before the table starts pay its first row, and the backtest report says so. The DP charge
    is added to each sale: a rebalance sells a stock at most once a day.
    """

    def _charges(self, side: Side, value: Decimal) -> Decimal:
        return charges_for(max(self._book.session, earliest_day()), side, value).total
