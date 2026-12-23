"""Past prices, with no way to ask for later ones."""

from __future__ import annotations

from datetime import date

from harness.market import Bar, Instrument, MarketDataProvider, Panel
from harness.tools import ToolError


class LaterBar(ToolError):
    """A strategy asked for a bar that had not closed yet."""


class BarView:
    """The bars of ``market`` that closed in ``session`` or before.

    The session is fixed when the view is made, by default the provider's newest one. A view that
    is kept does not start to show later bars when the provider gets them.
    """

    def __init__(self, market: MarketDataProvider, session: date | None = None) -> None:
        self._market = market
        self._session = session or market.last_session()

    @property
    def session(self) -> date:
        """The newest session it shows."""
        return self._session

    def instruments(self) -> list[Instrument]:
        return self._market.instruments()

    def bars(self, symbol: str, start: date | None = None, end: date | None = None) -> list[Bar]:
        bars, _ = self._market.bars(symbol, start, self._end(start, end))
        return bars

    def panel(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> Panel:
        """Wide frames keyed open/high/low/close/volume: sessions down, symbols across."""
        return self._market.panel(symbols, start, self._end(start, end))

    def _end(self, start: date | None, end: date | None) -> date:
        for day in (start, end):
            if day is not None and day > self._session:
                raise LaterBar(f"There is no bar for {day} yet. The newest is {self._session}.")
        return end or self._session


__all__ = ["BarView", "LaterBar"]
