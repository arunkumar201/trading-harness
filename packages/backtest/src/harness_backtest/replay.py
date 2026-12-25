"""Past prices, shown one session at a time.

A strategy and the paper account both read through :class:`ReplayProvider`, so neither can see a
session that hasn't happened yet. In paper trading the same code reads the live provider instead.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import cast

import pandas as pd
from harness.calendar import IST
from harness.charges import earliest_day, rates_on
from harness.domain import Coverage, IndexMembers
from harness.market import (
    Bar,
    DataMeta,
    Instrument,
    MarketDataProvider,
    Panel,
    ShareAction,
    listings,
)
from harness.ports import IndexSource
from harness.tools import ToolError

CLOSE = time(15, 30)


@dataclass(frozen=True)
class IndexUniverse:
    """The members of an index on each day, as known at that day's close."""

    index: str
    source: IndexSource

    def on(self, day: date) -> IndexMembers:
        return self.source.index_members(self.index, day, datetime.combine(day, CLOSE, IST))


class ReplayProvider:
    """``universe`` limits ``instruments`` to the index's members of the day. A day without any
    known list shows every stock."""

    def __init__(
        self,
        source: MarketDataProvider,
        day: date | None = None,
        universe: IndexUniverse | None = None,
    ) -> None:
        self._universe = universe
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
        if self._universe is not None:
            listed = members_of(listed, self._universe.on(self._day))
        close = self._source.panel([i.symbol for i in listed], end=self._day)["close"]
        traded = close.notna().any()
        return [i for i in listed if traded.get(i.symbol, False)]

    def bse_listings(self) -> list[Instrument]:
        """For a test that names them. An index has none."""
        if self._universe is not None:
            return []
        return [i for i in listings(self._source) if i.exchange != "NSE"]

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


def members_of(listed: list[Instrument], known: IndexMembers) -> list[Instrument]:
    if known.coverage is Coverage.NONE:
        return listed
    wanted = {str(m) for m in known.members}
    return [i for i in listed if f"{i.exchange}:{i.symbol}" in wanted]


def shown_on(listed: list[Instrument], members: Mapping[date, IndexMembers], day: date) -> set[str]:
    """The symbols a strategy may choose from on ``day``. Without an index that is every one."""
    return {i.symbol for i in (members_of(listed, members[day]) if members else listed)}


def sessions(source: MarketDataProvider, start: date | None, end: date | None) -> list[date]:
    """The days the source has prices for, between ``start`` and ``end``."""
    symbols = [i.symbol for i in source.instruments()]
    index = source.panel(symbols, start=start, end=end)["close"].index
    return [d.date() for d in cast("pd.DatetimeIndex", index)]


def charged(days: list[date]) -> list[date]:
    """``days`` from the first one with charge rates on. Raises ``NoRates`` when none has any."""
    if days:
        rates_on(days[-1])
    return [day for day in days if day >= earliest_day()]
