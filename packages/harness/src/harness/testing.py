"""A price source for tests, where the test writes the closes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta

import numpy as np
import pandas as pd

from harness.market import (
    FIELDS,
    DataMeta,
    Instrument,
    MarketDataProvider,
    Panel,
    ShareAction,
    _FrameProvider,
)


class FrameProvider(_FrameProvider):
    """Closes as traded, given by the test. ``visible`` rows can grow to simulate new sessions."""

    name = "test"
    synthetic = False

    def __init__(
        self,
        close: pd.DataFrame,
        visible: int | None = None,
        actions: Sequence[ShareAction] = (),
    ) -> None:
        self.actions = list(actions)
        self.close = close.astype(float)
        self.visible = visible if visible is not None else len(close)

    def instruments(self) -> list[Instrument]:
        return [Instrument(symbol=s, name=s, sector="IT") for s in self.close.columns]

    def meta(self) -> DataMeta:
        return DataMeta(source="test", as_of=self.last_session(), adjusted=True, synthetic=False)

    def _panel(self) -> Panel:
        close = self.close.iloc[: self.visible]
        return {f: close * 0 + 1000 if f == "volume" else close for f in FIELDS}

    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
        return [a for a in self.actions if a.symbol in symbols and start <= a.ex_date <= end]

    def advance(self, sessions: int = 1) -> None:
        self.visible = min(self.visible + sessions, len(self.close))


class SessionClock:
    """A clock that follows a provider: 16:30 IST on its newest session, plus ``step`` per call.

    It keeps prices fresh and orders apart in tests, and gives the same times on every run.
    """

    def __init__(
        self, provider: MarketDataProvider, step: timedelta = timedelta(seconds=1)
    ) -> None:
        self._provider = provider
        self._step = step
        self._calls = 0

    def __call__(self) -> datetime:
        self._calls += 1
        close = datetime.combine(self._provider.last_session(), time(11), tzinfo=UTC)
        return close + self._step * self._calls


def frame(
    columns: Mapping[str, Sequence[float]] | np.ndarray, start: str = "2024-01-01"
) -> pd.DataFrame:
    data = pd.DataFrame(columns)
    data.columns = [str(c) if not isinstance(c, int) else f"S{c}" for c in data.columns]
    data.index = pd.bdate_range(start, periods=len(data))
    return data
