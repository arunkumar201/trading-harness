"""The look-ahead check, done once for each strategy version.

A version is code, so the check needs no person's settings: it runs the strategy for a few sessions
on a few stocks of the source, deciding every day. That takes about a second.
"""

from __future__ import annotations

import copy
from functools import lru_cache

from harness.market import MarketDataProvider
from harness.research import BacktestSpec
from harness.strategy.registry import StrategyEntry
from harness.tools import ToolError

from harness_backtest.canary import Lookahead, check_lookahead

SESSIONS = 10
AFTER = 60  # sessions left after them, so that a peek far ahead has something to see
LOOKBACK = 20
STOCKS = 20
CHECKS = 3


def check_version(
    source: MarketDataProvider, strategy: StrategyEntry, *, shared: bool = False
) -> list[Lookahead] | None:
    """What :func:`check_lookahead` found for ``strategy``, or ``None`` if there are too few prices
    or too little memory.

    The answer is kept for as long as the process and the ``source`` live.

    Pass ``shared=True`` when others may be reading ``source`` now. The check then works on a copy,
    and doesn't catch a strategy that holds on to ``source`` itself.
    """
    try:
        return list(_check(source, strategy, shared))  # type: ignore[arg-type] # by identity
    except (ToolError, ValueError, MemoryError):  # too few prices to decide on, or no room left
        return None


@lru_cache(maxsize=32)
def _check(
    source: MarketDataProvider, strategy: StrategyEntry, shared: bool
) -> tuple[Lookahead, ...]:
    if shared:
        source = copy.copy(source)
    close = source.panel([i.symbol for i in source.instruments()])["close"]
    if len(close) <= LOOKBACK:
        raise ValueError("too few sessions to rank on")
    first = max(LOOKBACK, len(close) - SESSIONS - AFTER)
    window = close.iloc[first - LOOKBACK : first + SESSIONS]
    symbols = [str(s) for s in window.columns[window.notna().all()]][:STOCKS]
    if len(symbols) < 2:
        raise ValueError("too few stocks to choose from")
    settings = BacktestSpec.model_validate(
        {
            "strategy": strategy.name,
            "symbols": symbols,
            "lookback": LOOKBACK,
            "top_n": min(5, len(symbols) // 2),  # with every stock held, a ranking shows nothing
            "rebalance_days": 1,
        }
    )
    days = window.index[LOOKBACK:]
    found = check_lookahead(
        source,
        lambda _: strategy.make(settings),
        start=days[0].date(),
        end=days[-1].date(),
        checks=CHECKS,
        seeds=(1,),
    )
    return tuple(found)
