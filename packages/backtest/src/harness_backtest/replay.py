"""Past prices, shown one session at a time.

A strategy and the paper account both read through :class:`ReplayProvider`, so neither can see a
session that hasn't happened yet. In paper trading the same code reads the live provider instead.
"""

from __future__ import annotations

from datetime import date
from typing import cast

import pandas as pd
from harness.market import Bar, DataMeta, Instrument, MarketDataProvider, Panel, ShareAction
from harness.tools import ToolError


class ReplayProvider:
    def __init__(self, source: MarketDataProvider, day: date | None = None) -> None:
        self._source = source
        self._day = day or source.last_session()
        self.name = source.name
        self.synthetic = source.synthetic

    def advance_to(self, day: date) -> None:
        if day < self._day:
            raise ValueError("a replay can't go back in time")
        self._day = day

    def _until(self, end: date | None) -> date:
        return self._day if end is None else min(end, self._day)

    def instruments(self) -> list[Instrument]:
        listed = self._source.instruments()
        close = self._source.panel([i.symbol for i in listed], end=self._day)["close"]
        traded = close.notna().any()
        return [i for i in listed if traded.get(i.symbol, False)]

    def last_session(self) -> date:
        return self._day

    def meta(self) -> DataMeta:
        return self._source.meta().model_copy(update={"as_of": self._day})

    def raw_closes(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> pd.DataFrame:
        if start is not None and start > self._day:
            raise ToolError(f"There are no prices after {self._day} yet.")
        return self._source.raw_closes(symbols, start=start, end=self._until(end))

    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
        return self._source.share_actions(symbols, start, self._until(end))

    def bars(
        self, symbol: str, start: date | None = None, end: date | None = None
    ) -> tuple[list[Bar], DataMeta]:
        bars, _ = self._source.bars(symbol, start, self._until(end))
        return bars, self.meta()

    def panel(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> Panel:
        if start is not None and start > self._day:
            raise ToolError(f"There are no prices after {self._day} yet.")
        return self._source.panel(symbols, start=start, end=self._until(end))


def sessions(source: MarketDataProvider, start: date | None, end: date | None) -> list[date]:
    """The days the source has prices for, between ``start`` and ``end``."""
    symbols = [i.symbol for i in source.instruments()]
    index = source.panel(symbols, start=start, end=end)["close"].index
    return [d.date() for d in cast("pd.DatetimeIndex", index)]
