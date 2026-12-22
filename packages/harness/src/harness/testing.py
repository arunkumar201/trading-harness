"""A price source for tests, where the test writes the closes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd

from harness.market import FIELDS, DataMeta, Instrument, Panel, _FrameProvider


class FrameProvider(_FrameProvider):
    """Closes given by the test. ``visible`` rows can grow to simulate new sessions."""

    name = "test"
    synthetic = False

    def __init__(self, close: pd.DataFrame, visible: int | None = None) -> None:
        self.close = close.astype(float)
        self.visible = visible if visible is not None else len(close)

    def instruments(self) -> list[Instrument]:
        return [Instrument(symbol=s, name=s, sector="IT") for s in self.close.columns]

    def meta(self) -> DataMeta:
        return DataMeta(source="test", as_of=self.last_session(), adjusted=True, synthetic=False)

    def _panel(self) -> Panel:
        close = self.close.iloc[: self.visible]
        return {f: close * 0 + 1000 if f == "volume" else close for f in FIELDS}

    def advance(self, sessions: int = 1) -> None:
        self.visible = min(self.visible + sessions, len(self.close))


def frame(
    columns: Mapping[str, Sequence[float]] | np.ndarray, start: str = "2024-01-01"
) -> pd.DataFrame:
    data = pd.DataFrame(columns)
    data.columns = [str(c) if not isinstance(c, int) else f"S{c}" for c in data.columns]
    data.index = pd.bdate_range(start, periods=len(data))
    return data
