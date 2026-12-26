"""How the paper account did: its equity at each close, its return and risk, and a benchmark.

Equity is never worked out again from today's prices. When a session starts, the account records
what it was worth at the end of the one before, in a ``SessionStarted`` event. Those events are the
curve, so a later price, split or correction can't change a day that has passed.

It is the whole account in rupees: what it has in another currency counts at the rate of each
session, so a change of the rate is part of the return.

Rupees are ``Decimal``. Returns and risk are ratios of them, as fractions: 0.05 is 5%.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, cast

import pandas as pd
from oq_backtest import metrics
from pydantic import BaseModel

from harness.market import MarketDataProvider, daily_moves, index_level
from harness.money import Rupees

MIN_RETURNS = 20
"""Fewer daily returns than this say nothing about volatility."""
_LONGEST_BREAK = timedelta(days=14)
"""The exchange is never closed for this long, so a session is always found this far back."""


class Metric(BaseModel):
    """A fraction or ratio. When ``value`` is null, ``reason`` says why."""

    value: float | None
    reason: str | None = None


class PerformancePoint(BaseModel):
    """The account at the close of one session. ``benchmark`` starts at 100."""

    date: date
    equity: Rupees
    benchmark: float | None


class Benchmark(BaseModel):
    name: str
    note: str
    total_return: Metric


class PaperPerformance(BaseModel):
    """Returns are after charges. ``max_drawdown`` is 0 or below. ``volatility`` and ``sharpe`` are
    for a year of 252 sessions, and ``sharpe`` takes the risk-free rate as 0."""

    since: date
    as_of: date
    sessions: int
    points: list[PerformancePoint]
    total_return: Metric
    max_drawdown: Metric
    volatility: Metric
    sharpe: Metric
    benchmark: Benchmark
    excess_return: Metric
    source: str
    synthetic: bool


def paper_performance(
    provider: MarketDataProvider,
    started: Iterable[Mapping[str, Any]],
    *,
    as_of: date,
    equity: Decimal,
) -> PaperPerformance:
    """``started`` holds the payloads of the account's ``SessionStarted`` events, oldest first.

    ``equity`` is what the account is worth in its newest session, ``as_of``: its
    ``equity()``, and not the rupees alone that its snapshot shows.
    """
    closes: dict[date, Decimal] = {}
    previous: date | None = None
    for event in started:
        day = date.fromisoformat(event["session"])
        if day > as_of:
            break
        if "previous_session" in event:
            previous = date.fromisoformat(event["previous_session"])
        elif previous is None:  # saved before events had it
            previous = _session_before(provider, day)
        closes[previous] = Decimal(event["day_start_equity"])
        previous = day
    closes[as_of] = equity
    since = min(closes)

    levels = _benchmark(provider, since, as_of)
    points: list[PerformancePoint] = []
    for day in sorted(closes.keys() | levels.keys()):
        # Sessions are only passed over while the account held nothing, so its cash stayed the same.
        worth = closes[day] if day in closes else points[-1].equity
        points.append(PerformancePoint(date=day, equity=worth, benchmark=levels.get(day)))

    values = pd.Series([float(p.equity) for p in points])
    returns = values.pct_change().dropna()
    total = _change(points[0].equity, equity, len(points))
    base, last = points[0].benchmark, points[-1].benchmark
    if base is None or last is None:
        market = Metric(value=None, reason="There are no prices for the first or last session.")
    else:
        market = _change(base, last, len(points))
    volatility = _needs(MIN_RETURNS + 1, len(points)) or _metric(
        metrics.annualized_volatility(returns)
    )
    if volatility.value is None:
        sharpe = volatility
    elif volatility.value == 0:
        why = "The equity didn't move, so there is no risk to divide by."
        sharpe = Metric(value=None, reason=why)
    else:
        sharpe = _metric(metrics.sharpe(returns))
    if total.value is None or market.value is None:
        excess = Metric(value=None, reason=total.reason or market.reason)
    else:
        excess = _metric(total.value - market.value)
    meta = provider.meta()
    return PaperPerformance(
        since=since,
        as_of=as_of,
        sessions=len(points),
        points=points,
        total_return=total,
        max_drawdown=_needs(2, len(points)) or _metric(metrics.max_drawdown(values)),
        volatility=volatility,
        sharpe=sharpe,
        benchmark=Benchmark(
            name="Equal weight of every listed stock" + (" (sample data)" * meta.synthetic),
            note="Rebalanced at every close, without charges. It holds the stocks that trade "
            "today, so any that were delisted since are missing, which flatters it.",
            total_return=market,
        ),
        excess_return=excess,
        source=meta.source,
        synthetic=meta.synthetic,
    )


def _metric(value: float) -> Metric:
    return Metric(value=round(value, 6))


def _needs(sessions: int, have: int) -> Metric | None:
    if have >= sessions:
        return None
    are = "is" if have == 1 else "are"
    return Metric(value=None, reason=f"Needs {sessions} sessions, and there {are} {have}.")


def _change[N: (Decimal, float)](first: N, last: N, sessions: int) -> Metric:
    return _needs(2, sessions) or _metric(float(last / first) - 1.0)


def _closes(provider: MarketDataProvider, start: date, end: date) -> pd.DataFrame:
    symbols = [i.symbol for i in provider.instruments()]
    return provider.panel(symbols, start=start, end=end)["close"]


def _days(close: pd.DataFrame) -> list[date]:
    return list(cast("pd.DatetimeIndex", close.index).date)


def _session_before(provider: MarketDataProvider, day: date) -> date:
    days = _days(_closes(provider, day - _LONGEST_BREAK, day - timedelta(days=1)))
    return days[-1] if days else day - timedelta(days=1)


def _benchmark(provider: MarketDataProvider, since: date, as_of: date) -> dict[date, float]:
    close = _closes(provider, since, as_of)
    levels = index_level(daily_moves(close.to_numpy(dtype=float)))
    return dict(zip(_days(close), levels.round(4).tolist(), strict=True))


__all__ = [
    "MIN_RETURNS",
    "Benchmark",
    "Metric",
    "PaperPerformance",
    "PerformancePoint",
    "paper_performance",
]
