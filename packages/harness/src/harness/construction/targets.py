"""How much of the account each signal gets."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal

from harness.money import exact
from harness.risk import RiskLimits
from harness.strategy import BarView, Signal

SESSIONS_PER_YEAR = 252
_STEP = Decimal("1e-9")

Sizing = Callable[[Sequence[Signal], BarView], Mapping[str, float]]
"""Turns signals into a share of equity per stock, zero or more. A stock may be left out."""


@dataclass(frozen=True, slots=True)
class TargetPortfolio:
    """The share of equity to hold in each stock. Made by :func:`build_targets`."""

    weights: Mapping[str, Decimal]

    @property
    def gross(self) -> Decimal:
        return sum(self.weights.values(), Decimal(0))


def equal_weight(signals: Sequence[Signal], bars: BarView) -> dict[str, float]:
    """The whole account, split evenly."""
    return {s.symbol: 1 / len(signals) for s in signals}


@dataclass(frozen=True, slots=True)
class VolatilityTarget:
    """Gives each stock the same risk, so a calm stock gets more money than a jumpy one.

    ``annual`` is the volatility to aim for, shared evenly between the signals. The account stays
    at or below it, because the stocks never all move together. A stock whose volatility can't be
    measured, from too few prices or prices that don't move, gets nothing.
    """

    annual: float = 0.15
    lookback: int = 60
    """Sessions of daily returns to measure."""

    def __post_init__(self) -> None:
        if not 0 < self.annual < math.inf or self.lookback < 2:
            raise ValueError("a volatility target needs annual above 0 and lookback of 2 or more")

    def __call__(self, signals: Sequence[Signal], bars: BarView) -> dict[str, float]:
        if not signals:
            return {}
        # Two calendar days for each session leaves room for weekends and holidays.
        start = bars.session - timedelta(days=self.lookback * 2 + 10)
        close = bars.panel([s.symbol for s in signals], start=start)["close"]
        returns = close.pct_change(fill_method=None).iloc[-self.lookback :]
        measured = returns.count() >= max(2, self.lookback // 2)
        yearly = returns.std() * math.sqrt(SESSIONS_PER_YEAR)
        share = self.annual / len(signals)
        return {
            str(symbol): share / float(risk)
            for symbol, risk in yearly[measured].items()
            if float(risk) > 1e-9
        }


def build_targets(
    signals: Sequence[Signal],
    limits: RiskLimits,
    *,
    bars: BarView,
    sizing: Sizing = equal_weight,
) -> TargetPortfolio:
    """Size the signals. Weights over the gross limit are all scaled down by the same factor."""
    symbols = {s.symbol for s in signals}
    if len(symbols) < len(signals):
        raise ValueError("there are two signals for one stock")
    sized = sizing(signals, bars)
    for symbol, weight in sized.items():
        if symbol not in symbols:
            raise ValueError(f"{symbol} was sized without a signal")
        if not math.isfinite(weight) or weight < 0:
            raise ValueError(f"{symbol} can't have a weight of {weight}")
    weights = {symbol: exact(weight) for symbol, weight in sized.items() if weight > 0}
    gross, limit = sum(weights.values(), Decimal(0)), exact(limits.max_gross_exposure_pct) / 100
    scale = limit / gross if gross > limit else Decimal(1)
    # Rounded down, so that the rounding can't take the sum back over the limit.
    rounded = {s: (w * scale).quantize(_STEP, rounding=ROUND_DOWN) for s, w in weights.items()}
    return TargetPortfolio({s: w for s, w in rounded.items() if w})


__all__ = ["Sizing", "TargetPortfolio", "VolatilityTarget", "build_targets", "equal_weight"]
