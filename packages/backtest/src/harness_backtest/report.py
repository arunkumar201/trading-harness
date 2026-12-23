"""Numbers from a run, with the warnings that belong next to them.

Return and risk figures come from Vibe-Trading's ``backtest.metrics`` and ``backtest.validation``.
"""

from __future__ import annotations

import math
from collections import Counter
from datetime import date
from typing import Any, cast

import pandas as pd
from backtest.metrics import calc_metrics
from backtest.models import TradeRecord
from backtest.validation import bootstrap_sharpe_ci
from harness.domain import Coverage

from harness_backtest.charges import earliest_day
from harness_backtest.engine import Filled, RunResult, Split

SHORT = 252
FEW_TRADES = 30
METRICS = (
    "final_value",
    "total_return",
    "annual_return",
    "max_drawdown",
    "sharpe",
    "sortino",
    "calmar",
    "win_rate",
    "profit_factor",
    "trade_count",
    "benchmark_return",
    "excess_return",
    "information_ratio",
)


def trades(result: RunResult) -> list[TradeRecord]:
    """Closed trades at average cost, with both sides' charges taken off."""
    held: dict[str, tuple[int, float, float, pd.Timestamp]] = {}  # qty, price, charges, since
    out = []
    days = list(cast("pd.DatetimeIndex", result.equity.index).date)
    # A session's splits happen before its fills.
    events: list[Split | Filled] = [*result.splits, *result.fills]
    for fill in sorted(events, key=lambda e: e.day):
        if isinstance(fill, Split):
            if fill.symbol in held:
                have, cost, charges, since = held.pop(fill.symbol)
                after = have * fill.ratio.numerator // fill.ratio.denominator
                if after:  # the cash paid for a part share is not counted as a trade
                    held[fill.symbol] = (after, cost / float(fill.ratio), charges, since)
            continue
        symbol, quantity, price = fill.symbol, fill.quantity, fill.price
        day = pd.Timestamp(fill.day)
        have, cost, charges, since = held.get(symbol, (0, 0.0, 0.0, day))
        if fill.side == "BUY":
            total = have + quantity
            average = (have * cost + quantity * price) / total
            held[symbol] = (total, average, charges + fill.charges, since)
            continue
        if not have:
            continue
        share = charges * quantity / have
        paid = share + fill.charges
        pnl = (price - cost) * quantity - paid
        out.append(
            TradeRecord(
                symbol=symbol,
                direction=1,
                entry_price=cost,
                exit_price=price,
                entry_time=since,
                exit_time=day,
                size=quantity,
                leverage=1.0,
                pnl=pnl,
                pnl_pct=pnl / (cost * quantity) * 100,
                exit_reason="signal",
                holding_bars=float(days.index(day.date()) - days.index(since.date())),
                commission=paid,
            )
        )
        held[symbol] = (have - quantity, cost, charges - share, since)
        if have == quantity:
            del held[symbol]
    return out


def build_report(result: RunResult) -> dict[str, Any]:
    """A JSON-ready report. Rates are fractions; a figure that can't be worked out is ``None``."""
    closed = trades(result)
    start_cash = float(result.account.starting_cash)
    metrics = calc_metrics(
        result.equity, closed, start_cash, bench_ret=result.benchmark, nullable_sortino=True
    )
    interval = bootstrap_sharpe_ci(result.equity, initial_capital=start_cash)
    refused = Counter(s.reason for s in result.sent if s.reason)
    cancelled = Counter(result.cancelled)
    index = cast("pd.DatetimeIndex", result.equity.index)
    stopped = result.stopped_on
    return {
        "source": result.source,
        "synthetic": result.synthetic,
        "from": index[0].date().isoformat(),
        "to": index[-1].date().isoformat(),
        "sessions": len(index),
        "decisions": len(result.decisions),
        "orders_filled": len(result.fills),
        "fills_blocked": dict(result.blocked),
        "orders_refused": dict(refused),
        "orders_cancelled": dict(cancelled),
        "charges_inr": float(result.account.charges_paid),
        "stopped_on": None if stopped is None else stopped.isoformat(),
        "metrics": {name: _number(metrics.get(name)) for name in METRICS},
        "sharpe_interval": None
        if "error" in interval
        else [_number(interval["ci_lower"]), _number(interval["ci_upper"])],
        "equity": [
            {"date": d.isoformat(), "value": round(float(v), 2)}
            for d, v in zip(index.date, result.equity, strict=True)
        ],
        "index": _index(result),
        "warnings": _warnings(result, len(result.fills), refused),
    }


def _index(result: RunResult) -> dict[str, Any] | None:
    """Which index gave the stock list, and on how many sessions how much of it was known."""
    if not result.members:
        return None
    last = list(result.members.values())[-1]
    days = Counter(known.coverage for known in result.members.values())
    return {
        "name": last.index,
        "first_covered": None if last.first_covered is None else last.first_covered.isoformat(),
        "sources": sorted({s for known in result.members.values() for s in known.sources}),
        "sessions": {str(coverage): days[coverage] for coverage in Coverage},
    }


def _universe_warnings(result: RunResult) -> list[str]:
    fixed = (
        "With real data that leaves out delisted companies, which makes results look better "
        "(survivorship bias)."
    )
    if not result.members:
        return [f"The stock list is today's list, used for the whole period. {fixed}"]
    out = []
    name = next(iter(result.members.values())).index
    days = Counter(known.coverage for known in result.members.values())
    if days[Coverage.NONE]:
        out.append(
            f"There is no member list of {name} for {days[Coverage.NONE]} of "
            f"{len(result.members)} sessions, so today's stock list was used on them. {fixed}"
        )
    if days[Coverage.PARTIAL]:
        out.append(
            f"The member list of {name} may be incomplete on {days[Coverage.PARTIAL]} of "
            f"{len(result.members)} sessions."
        )
    if result.unpriced:
        out.append(
            f"{len(result.unpriced)} members of {name} have no prices and were left out, for "
            f"example {result.unpriced[0]}. If they failed, results look better than they were."
        )
    outside = {
        symbol
        for day, targets in result.decisions.items()
        if result.members[day].coverage is not Coverage.NONE
        for symbol in set(targets) - {m.symbol for m in result.members[day].members}
    }
    if outside:
        out.append(
            f"The strategy chose {len(outside)} stocks on days they were not known members of "
            f"{name}."
        )
    return out


def _number(value: Any) -> float | None:
    if value is None:
        return None
    value = float(value)
    return round(value, 6) if math.isfinite(value) else None


def _band_known(result: RunResult, symbol: str, day: date) -> bool:
    rule = None if result.rules is None else result.rules.rule(symbol, day)
    listed = rule is not None and rule.circuit_band_pct is not None
    return listed or result.bands.known(symbol, day)


def _warnings(result: RunResult, filled: int, refused: Counter[str]) -> list[str]:
    out = []
    if result.stopped_on is not None:
        out.append(
            f"A risk limit stopped trading on {result.stopped_on}. Nothing was bought or sold "
            "after that day, as in paper trading until a person releases the stop."
        )
    if result.untraded:
        out.append(
            f"{', '.join(result.untraded)} did not trade on the last day, so the value counts a "
            "last price that nobody may be able to get."
        )
    if result.synthetic:
        out.append("These prices are made up. The result says nothing about a real market.")
    if not result.adjusted:
        out.append("Prices are not adjusted for splits and bonuses.")
    else:
        out.append(
            "Prices are adjusted with every corporate action known today, not only the ones known "
            "on each day."
        )
    out += _universe_warnings(result)
    first = result.equity.index[0].date()
    if first < earliest_day():
        out.append(f"Charges before {earliest_day()} use that day's rates, the oldest listed.")
    used = [(s.ticket.symbol, s.day) for s in result.sent]
    used += [(f.symbol, f.day) for f in result.fills]
    assumed = len({symbol for symbol, day in used if not _band_known(result, symbol, day)})
    if assumed:
        default = result.bands.default
        band = "no" if default is None else f"a {float(default):.0%}"
        out.append(f"{assumed} stocks have no price band listed, so {band} band was assumed.")
    most = result.account.limits.max_auto_fills_per_strategy
    if filled >= most:
        out.append(
            f"In paper trading a person has to resume the strategy after {most} automatic fills. "
            f"This backtest filled {filled} without stopping."
        )
    if filled < FEW_TRADES:
        out.append(f"Only {filled} orders filled, too few to tell skill from luck.")
    if len(result.equity) < SHORT:
        out.append(f"The test covers {len(result.equity)} sessions, less than a year.")
    if refused:
        out.append(f"{sum(refused.values())} orders were not placed; see orders_refused.")
    return out
