"""Catch a strategy that reads the future.

The check builds the strategy twice: on the real prices, and on prices where everything after a
day is scrambled. Up to that day both must decide the same. A strategy that differs has read a
price it could not have known, whether through its own data source, the original source or anything
it computed when it was built. Data it took before the check started is not caught.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from typing import cast

import numpy as np
import pandas as pd
from harness.construction import Sizing, equal_weight
from harness.market import FIELDS, Bar, DataMeta, Instrument, MarketDataProvider, Panel, ShareAction
from harness.strategy import Strategy

from harness_backtest.engine import run_backtest

StrategyFactory = Callable[[MarketDataProvider], Strategy]


class ScrambledFuture:
    """``source`` up to ``after``, noise from then on."""

    def __init__(self, source: MarketDataProvider, after: date, seed: int = 0) -> None:
        self._source = source
        self._share_actions = source.share_actions  # kept, as the source is stood in for later
        self.after = after
        self.name = source.name
        self.synthetic = source.synthetic
        symbols = [i.symbol for i in source.instruments()]
        panel = source.panel(symbols)
        close = panel["close"]
        rng = np.random.default_rng(seed)
        # One factor per day and stock for the four prices, so a day's high stays above its low.
        price_noise, volume_noise = np.exp(rng.normal(0.0, 0.5, (2, *close.shape)))
        past = close.index <= pd.Timestamp(after)
        price_noise[past] = volume_noise[past] = 1.0
        self._panel = {
            name: (frame * volume_noise).round()
            if name == "volume"
            else (frame * price_noise).round(2)
            for name, frame in panel.items()
        }
        self._raw = (source.raw_closes(symbols) * price_noise).round(2)

    def instruments(self) -> list[Instrument]:
        return self._source.instruments()

    def last_session(self) -> date:
        return self._source.last_session()

    def meta(self) -> DataMeta:
        return self._source.meta()

    def raw_closes(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> pd.DataFrame:
        lo = None if start is None else pd.Timestamp(start)
        hi = None if end is None else pd.Timestamp(end)
        return cast("pd.DataFrame", self._raw.loc[lo:hi, symbols])

    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
        # A later split is news from the future too.
        return self._share_actions(symbols, start, min(end, self.after))

    def panel(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> Panel:
        lo = None if start is None else pd.Timestamp(start)
        hi = None if end is None else pd.Timestamp(end)
        return {name: frame.loc[lo:hi, symbols] for name, frame in self._panel.items()}

    def bars(
        self, symbol: str, start: date | None = None, end: date | None = None
    ) -> tuple[list[Bar], DataMeta]:
        frames = self.panel([symbol], start, end)
        rows = pd.DataFrame({name: frame[symbol] for name, frame in frames.items()}).dropna()
        bars = [
            Bar(date=d, open=o, high=h, low=lo, close=c, volume=int(v))
            for d, (o, h, lo, c, v) in zip(
                cast("pd.DatetimeIndex", rows.index).date,
                rows[list(FIELDS)].to_numpy(dtype=float).tolist(),
                strict=True,
            )
        ]
        return bars, self.meta()


@contextmanager
def _standing_in(source: MarketDataProvider, future: ScrambledFuture) -> Iterator[None]:
    """Make ``source`` itself answer with ``future``, for a strategy that holds on to it."""
    names = ("panel", "raw_closes", "bars", "share_actions")
    own = {name: vars(source)[name] for name in names if name in vars(source)}
    try:
        for name in names:
            setattr(source, name, getattr(future, name))
        yield
    finally:
        for name in names:
            vars(source).pop(name, None)
        vars(source).update(own)


@dataclass(frozen=True, slots=True)
class Lookahead:
    day: date  # the decision that changed
    scrambled_after: date


def check_lookahead(
    source: MarketDataProvider,
    make_strategy: StrategyFactory,
    *,
    sizing: Sizing = equal_weight,
    start: date | None = None,
    end: date | None = None,
    checks: int = 5,
    seeds: tuple[int, ...] = (1, 2),
) -> list[Lookahead]:
    """Decisions that changed when the future did. An empty list means none were found.

    Up to ``checks`` decision days are tested, spread over the run. Passing is evidence, not proof:
    a peek that happens to leave every tested decision the same is missed.
    """
    real = run_backtest(source, make_strategy(source), sizing=sizing, start=start, end=end)
    days = list(real.decisions)
    if not days:
        raise ValueError("the strategy never decided anything, so there is nothing to check")
    picked = sorted({days[i] for i in np.linspace(0, len(days) - 1, checks).round().astype(int)})
    found = []
    for day in picked:
        for seed in seeds:
            future = ScrambledFuture(source, day, seed)
            with _standing_in(source, future):
                again = run_backtest(
                    future, make_strategy(future), sizing=sizing, start=start, end=day
                )
            expected = {d: w for d, w in real.decisions.items() if d <= day}
            changed = [
                d
                for d in sorted(set(expected) | set(again.decisions))
                if expected.get(d) != again.decisions.get(d)
            ]
            if changed:
                found.append(Lookahead(day=changed[0], scrambled_after=day))
                break
    return found
