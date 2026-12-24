"""Catch a strategy that reads the future.

The check builds the strategy again with a different future after some day: first with every later
price scrambled, then with every later session cut off. Up to that day it must decide as it did on
the real prices. A strategy that differs has read something it could not have known, whether through
its own data source, the original source or anything it computed when it was built. Data it took
before the check started is not caught, and neither is today's stock list from ``instruments()``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from functools import partial
from typing import cast

import numpy as np
import pandas as pd
from harness.construction import Sizing, equal_weight
from harness.market import (
    FIELDS,
    Bar,
    DataMeta,
    Instrument,
    MarketDataProvider,
    Panel,
    ShareAction,
    listings,
)
from harness.strategy import BarView, PortfolioView, Signal, Strategy

from harness_backtest.engine import RunResult, run_backtest

StrategyFactory = Callable[[MarketDataProvider], Strategy]


class ScrambledFuture:
    """``source`` up to ``after``, then noise, or nothing at all if ``seed`` is ``None``.

    Noise keeps the later dates and gaps. Cutting them off also hides when the data ends and which
    stocks stop trading. ``also`` names stocks that the source has prices for but no longer lists.
    """

    def __init__(
        self,
        source: MarketDataProvider,
        after: date,
        seed: int | None = 0,
        also: Iterable[str] = (),
    ) -> None:
        self._source = source
        # Kept, as the source is stood in for later.
        self._share_actions, self._meta = source.share_actions, source.meta
        self._last_session = source.last_session() if seed is not None else after
        self.after = after
        self.name = source.name
        self.synthetic = source.synthetic
        symbols = list(dict.fromkeys([*(i.symbol for i in listings(source)), *also]))
        panel = source.panel(symbols)
        raw = source.raw_closes(symbols)
        if seed is None:
            cut = pd.Timestamp(after)
            self._panel = {name: frame.loc[:cut] for name, frame in panel.items()}
            self._raw = raw.loc[:cut]
            return
        close = panel["close"]
        rng = np.random.default_rng(seed)
        # One factor per day and stock for the four prices, so a day's high stays above its low.
        price_noise, volume_noise = np.exp(rng.normal(0.0, 0.5, (2, *close.shape)))
        past = close.index <= pd.Timestamp(after)

        def noisy(frame: pd.DataFrame, noise: np.ndarray, digits: int) -> pd.DataFrame:
            # The past stays to the last digit. Adjusted prices are no whole paise, and rounding
            # them can swap two stocks that rank close together.
            later = (frame * noise).round(digits)
            later.loc[past] = frame.loc[past]
            return later

        self._panel = {
            name: noisy(frame, volume_noise, 0)
            if name == "volume"
            else noisy(frame, price_noise, 2)
            for name, frame in panel.items()
        }
        self._raw = noisy(raw, price_noise, 2)

    def instruments(self) -> list[Instrument]:
        return self._source.instruments()

    def bse_listings(self) -> list[Instrument]:
        return [i for i in listings(self._source) if i.exchange != "NSE"]

    def last_session(self) -> date:
        return self._last_session

    def meta(self) -> DataMeta:
        meta = self._meta()
        if meta.as_of is None:
            return meta
        return meta.model_copy(update={"as_of": min(meta.as_of, self._last_session)})

    def raw_closes(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> pd.DataFrame:
        (raw,) = _cut([self._raw], symbols, start, end)
        return raw

    def share_actions(self, symbols: list[str], start: date, end: date) -> list[ShareAction]:
        # A later split is news from the future too.
        return self._share_actions(symbols, start, min(end, self.after))

    def panel(
        self, symbols: list[str], start: date | None = None, end: date | None = None
    ) -> Panel:
        frames = _cut(list(self._panel.values()), symbols, start, end)
        return dict(zip(self._panel, frames, strict=True))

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


def _cut(
    frames: list[pd.DataFrame], symbols: list[str], start: date | None, end: date | None
) -> list[pd.DataFrame]:
    """``loc[start:end, symbols]`` of frames that share their index and columns, looked up once: a
    replay asks for prices several times a session."""
    index, columns = frames[0].index, frames[0].columns
    lo = 0 if start is None else int(index.searchsorted(pd.Timestamp(start), side="left"))
    hi = len(index) if end is None else int(index.searchsorted(pd.Timestamp(end), side="right"))
    places = columns.get_indexer(pd.Index(symbols, dtype=columns.dtype))
    if (places < 0).any():
        unknown = [s for s, place in zip(symbols, places, strict=True) if place < 0]
        raise KeyError(f"no prices for {unknown}")
    return [
        pd.DataFrame(
            frame.to_numpy()[lo:hi][:, places], index=index[lo:hi], columns=columns[places]
        )
        for frame in frames
    ]


@contextmanager
def _standing_in(source: MarketDataProvider, future: ScrambledFuture) -> Iterator[None]:
    """Make ``source`` itself answer with ``future``, for a strategy that holds on to it."""
    names = ("panel", "raw_closes", "bars", "share_actions", "last_session", "meta")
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
    scrambled_after: date  # prices after this day were scrambled or cut off
    symbols: tuple[str, ...]  # the stocks whose weight changed on ``day``
    error: str | None = None  # what the strategy raised, if it broke once the future changed


class _UntilItBreaks:
    """Asks a strategy until it raises, then decides nothing more."""

    id = "until-it-breaks"

    def __init__(self, make: Callable[[], Strategy]) -> None:
        self._make = make
        self._strategy: Strategy | None = None
        self.error: str | None = None

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        if self.error is not None:
            return None
        try:
            if self._strategy is None:
                self._strategy = self._make()
            return self._strategy.on_bar(bars, portfolio)
        except MemoryError:  # says nothing about the strategy
            raise
        except Exception as error:
            self.error = f"{type(error).__name__}: {error}"
            return None


def _changed(was: Mapping[str, float] | None, now: Mapping[str, float] | None) -> list[str] | None:
    """The stocks whose weight differs, or ``None`` if the decision is the same.

    Sums over a longer table can round differently, so the last digits don't count.
    """
    if was is None or now is None:
        return None if was is now else sorted({*(was or {}), *(now or {})})
    pairs = {s: (was.get(s, 0.0), now.get(s, 0.0)) for s in {*was, *now}}
    differ = [s for s, (a, b) in pairs.items() if not math.isclose(a, b, abs_tol=1e-12)]
    return sorted(differ) or None


def check_lookahead(
    source: MarketDataProvider,
    make_strategy: StrategyFactory,
    *,
    sizing: Sizing = equal_weight,
    start: date | None = None,
    end: date | None = None,
    checks: int = 5,
    seeds: tuple[int, ...] = (1, 2),
    real: RunResult | None = None,
    replay: Callable[..., RunResult] = run_backtest,
    also: Iterable[str] = (),
) -> list[Lookahead]:
    """Decisions that changed when the future did. An empty list means none were found.

    A strategy that works on the real prices but raises once the future changed is reported too,
    with its error. Up to ``checks`` decision days are tested, spread over the run. Passing is
    evidence, not proof: a peek that happens to leave every tested decision the same is missed.

    ``replay`` is :func:`run_backtest` with settings of its own, such as the charges. ``real`` is a
    run that was already done with the same settings, which saves doing it again.
    ``also`` names the stocks the strategy reads that ``source`` no longer lists.
    """
    if real is None:
        real = replay(source, make_strategy(source), sizing=sizing, start=start, end=end)
    days = list(real.decisions)
    if not days:
        raise ValueError("the strategy never decided anything, so there is nothing to check")
    picked = sorted({days[i] for i in np.linspace(0, len(days) - 1, checks).round().astype(int)})
    found = []
    for day in picked:
        for seed in (*seeds, None):
            future = ScrambledFuture(source, day, seed, also)
            strategy = _UntilItBreaks(partial(make_strategy, future))
            with _standing_in(source, future):
                again = replay(future, strategy, sizing=sizing, start=start, end=day).decisions
            expected = {d: w for d, w in real.decisions.items() if d <= day}
            changed = [
                (d, symbols)
                for d in sorted({*expected, *again})
                if (symbols := _changed(expected.get(d), again.get(d))) is not None
            ]
            if changed:
                first, symbols = changed[0]
                found.append(Lookahead(first, day, tuple(symbols), strategy.error))
                break
    return found
