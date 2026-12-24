"""What holding every stock in equal parts would have earned, after the same costs.

A strategy has to beat this to be worth the trouble. It is worked out with arrays and parts of
shares, so that it stays an even split however many stocks there are.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import date

import numpy as np
import pandas as pd

from harness_backtest.charges import BROKERAGE, earliest_day, rates_on

REBALANCE = 21


def equal_parts(
    close: pd.DataFrame,
    choices: Mapping[date, Collection[str]],
    decided: Collection[date],
    *,
    cash: float,
    slippage_bps: float,
    costs: str = "zerodha",
) -> pd.Series[float]:
    """Daily returns of an even split of ``choices``, the stocks to choose from on each day.

    It buys at the close after the run's first decision, as the run does. It is evened out again on
    the run's decision days, at most every ``REBALANCE`` sessions, so that a strategy that decides
    daily isn't compared with one that pays for trading daily. A stock that has stopped trading
    can't be sold, so it keeps its last price.
    """
    days = [day.date() for day in pd.DatetimeIndex(close.index)]
    decided = set(decided) or {days[0]}
    names = np.array([str(c) for c in close.columns])
    traded = np.isfinite(close.to_numpy(dtype=float))
    prices = close.ffill().fillna(0.0).to_numpy(dtype=float)
    shares = np.zeros(len(names))
    values = np.empty(len(days))
    wanted: np.ndarray | None = None
    last = -REBALANCE
    for i, day in enumerate(days):
        now = traded[i]
        worth = np.where(now, shares * prices[i], 0.0)
        money = cash + worth.sum()
        if wanted is not None and money > 0:
            buy = wanted & now
            target = np.where(buy, money / max(int(buy.sum()), 1), 0.0)
            cost = _cost(day, target - worth, slippage_bps, costs)
            # The costs come out of what is bought. With nothing to buy they come out of the cash.
            kept = target * (1 - cost / money) if buy.any() else target
            cash = money - cost - kept.sum()
            shares[now] = kept[now] / prices[i][now]
            wanted = None
        if day in decided and i - last >= REBALANCE:
            wanted, last = np.isin(names, list(choices[day])), i
        values[i] = cash + shares @ prices[i]
    returns = pd.Series(values, index=close.index).pct_change(fill_method=None)
    return returns.fillna(0.0)


def _cost(day: date, change: np.ndarray, slippage_bps: float, costs: str) -> float:
    slippage = float(np.abs(change).sum()) * slippage_bps / 10_000
    if costs == "zero":
        return slippage
    rates = rates_on(max(day, earliest_day()))
    levies = (rates.exchange + rates.sebi + BROKERAGE[costs]) * (1 + rates.gst)
    bought, sold = change[change > 0].sum(), -change[change < 0].sum()
    return float(
        bought * float(rates.stt_buy + levies + rates.stamp_buy)
        + sold * float(rates.stt_sell + levies)
        + slippage
        + np.count_nonzero(change < 0) * float(rates.dp_per_sell)
    )
