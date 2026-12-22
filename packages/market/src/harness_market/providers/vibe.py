"""Daily history through any Vibe-Trading data loader (``vendor/vibe-trading``, MIT).

The loader is passed in, so this package does not import the copied code until asked.
``VibeSource.yahoo()`` needs it installed: ``uv pip install -e vendor/vibe-trading``. Yahoo is an
unofficial feed with no key; check its terms before showing its data to anyone else.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import date, datetime
from typing import Any, Protocol

import pandas as pd

from harness_market.ids import InstrumentId
from harness_market.session import IST, OPEN, MarketCalendar
from harness_market.types import TimeBar, price

log = logging.getLogger(__name__)


class Loader(Protocol):
    name: str

    def fetch(
        self, codes: list[str], start_date: str, end_date: str, *, interval: str = "1D"
    ) -> dict[str, pd.DataFrame]: ...


class VibeSource:
    synthetic = False

    def __init__(
        self,
        loader: Loader,
        *,
        adjusted: bool,
        calendar: MarketCalendar | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(IST),
    ) -> None:
        """``adjusted``: whether this loader's prices already include splits and dividends."""
        self.loader = loader
        self.adjusted = adjusted
        self.name = f"vibe_{loader.name}"
        self.dropped_rows = 0
        self.calendar = calendar or MarketCalendar()
        self.clock = clock

    @classmethod
    def yahoo(cls) -> VibeSource:
        try:
            from backtest.loaders.yahoo_loader import DataLoader  # type: ignore  # optional copy
        except ImportError as error:
            raise RuntimeError(
                "The Vibe-Trading loaders are not installed. "
                "Run: uv pip install -e vendor/vibe-trading"
            ) from error
        loader: Any = DataLoader()
        return cls(loader, adjusted=True)

    def daily(self, instruments: Sequence[InstrumentId], start: date, end: date) -> list[TimeBar]:
        codes = {i.suffixed(): i for i in instruments}
        frames = self.loader.fetch(list(codes), start.isoformat(), end.isoformat(), interval="1D")
        out = []
        for code, frame in frames.items():
            instrument = codes.get(code)
            if instrument is None:
                continue
            for stamp, row in frame.iterrows():
                bar = self._bar(instrument, pd.Timestamp(str(stamp)), row)
                if bar is None:
                    self.dropped_rows += 1
                elif start <= bar.start.date() <= end and self.calendar.finished(
                    bar.start.date(), self.clock()
                ):
                    out.append(bar)
        if self.dropped_rows:
            log.warning("market_rows_dropped source=%s total=%d", self.name, self.dropped_rows)
        return out

    def _bar(self, instrument: InstrumentId, stamp: pd.Timestamp, row: pd.Series) -> TimeBar | None:
        """None for a row that can't be a real day: bad numbers or prices that don't fit."""
        try:
            opened, high, low, close = (price(row[f]) for f in ("open", "high", "low", "close"))
            volume = int(row["volume"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        if low <= 0 or volume < 0 or high < max(opened, close) or low > min(opened, close):
            return None
        return TimeBar(
            instrument=instrument,
            interval="1d",
            start=datetime.combine(stamp.date(), OPEN, IST),
            open=opened,
            high=high,
            low=low,
            close=close,
            volume=volume,
            source=self.name,
        )
