"""Numbers from a run, with the warnings that belong next to them.

The Sharpe range and some ratios come from Vibe-Trading's ``backtest.validation`` and
``backtest.metrics``; the rest are in :mod:`harness_backtest.metrics`.

Everything here is about the past. No wording may call a result an expected profit.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import replace
from datetime import date
from typing import Any, cast

import pandas as pd
from backtest.metrics import calc_metrics
from backtest.models import TradeRecord
from backtest.validation import bootstrap_sharpe_ci
from harness.charges import SOURCES, earliest_day
from harness.domain import Coverage

from harness_backtest.canary import Lookahead
from harness_backtest.engine import Filled, RunResult, Split
from harness_backtest.metrics import (
    FLAT,
    YEAR,
    Figures,
    before_costs,
    by_month,
    by_stock,
    by_year,
    daily_returns,
    measure,
    trading,
)
from harness_backtest.run_card import SEED

FEW_TRADES = 30
HALF = 0.5


Held = tuple[int, float, float, pd.Timestamp]  # quantity, average price, charges, since


def trades(result: RunResult) -> list[TradeRecord]:
    """Closed trades at average cost, with both sides' charges taken off."""
    return trades_and_held(result)[0]


def trades_and_held(result: RunResult) -> tuple[list[TradeRecord], dict[str, Held]]:
    """The closed trades, and what was still held at the end by stock."""
    held: dict[str, Held] = {}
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
    return out, held


def build_report(
    result: RunResult, *, seed: int = SEED, lookahead: list[Lookahead] | None = None
) -> dict[str, Any]:
    """A JSON-ready report. Rates are fractions, and every figure is after costs unless its name
    says otherwise. One that can't be worked out is ``None``, and ``not_defined`` says why.

    ``lookahead`` is what ``check_lookahead`` found for this strategy. Without it the report warns
    that nobody checked.

    The figures end on the day a risk limit stopped trading, because the days after it say nothing
    about the strategy. ``whole_period`` then has the same figures for every session.
    """
    traded = _until_the_stop(result)
    closed = trades(traded)
    refused = Counter(s.reason for s in result.sent if s.reason)
    cancelled = Counter(result.cancelled)
    index = cast("pd.DatetimeIndex", result.equity.index)
    stopped = result.stopped_on
    return {
        "source": result.source,
        "synthetic": result.synthetic,
        **_period(traded, closed, seed),
        "decisions": len(result.decisions),
        "orders_filled": len(result.fills),
        "fills_blocked": dict(result.blocked),
        "orders_refused": dict(refused),
        "orders_cancelled": dict(cancelled),
        "charges_inr": float(result.account.charges_paid),
        "stopped_on": None if stopped is None else stopped.isoformat(),
        "whole_period": None if traded is result else _period(result, trades(result), seed),
        "periods": by_year(result),
        "equity": [
            {"date": d.isoformat(), "value": round(float(v), 2)}
            for d, v in zip(index.date, result.equity, strict=True)
        ],
        "index": _index(result),
        "lookahead": None
        if lookahead is None
        else [
            {
                "day": found.day.isoformat(),
                "scrambled_after": found.scrambled_after.isoformat(),
                "symbols": list(found.symbols),
                "error": found.error,
            }
            for found in lookahead
        ],
        "warnings": _lookahead_warnings(lookahead)
        + _warnings(result, len(traded.equity), len(closed), refused),
    }


def _until_the_stop(result: RunResult) -> RunResult:
    """``result`` without the sessions after a risk limit stopped trading, or as it is."""
    stop = result.stopped_on
    if stop is None or stop == result.equity.index[-1].date():
        return result
    return replace(
        result,
        equity=result.equity.loc[: pd.Timestamp(stop)],
        benchmark=result.benchmark.loc[: pd.Timestamp(stop)],
        fills=[fill for fill in result.fills if fill.day <= stop],
    )


def _period(result: RunResult, closed: list[TradeRecord], seed: int) -> dict[str, Any]:
    """The figures of all sessions of ``result``, with their dates."""
    start = result.starting_cash
    figures = _figures(result, closed)
    interval: dict[str, Any] = {}
    if figures.values["sharpe"] is not None:
        interval = bootstrap_sharpe_ci(result.equity, initial_capital=start, seed=seed)
    index = cast("pd.DatetimeIndex", result.equity.index)
    return {
        "from": index[0].date().isoformat(),
        "to": index[-1].date().isoformat(),
        "sessions": len(index),
        "metrics": figures.values,
        "not_defined": figures.not_defined,
        "before_costs": measure(before_costs(result), start).values,
        "benchmark": {
            "name": "Equal parts of every stock the strategy could choose, after costs",
            **measure((1 + result.benchmark).cumprod(), 1.0).values,
        },
        "sharpe_interval": [_number(interval["ci_lower"]), _number(interval["ci_upper"])]
        if "ci_lower" in interval
        else None,
    }


def _figures(result: RunResult, closed: list[TradeRecord]) -> Figures:
    """After costs. The ratios that :mod:`.metrics` doesn't have come from ``calc_metrics``, which
    writes 0 where a ratio has nothing to divide by.
    """
    start = result.starting_cash
    out, more = measure(result.equity, start), trading(result)
    out.values |= more.values
    out.not_defined |= more.not_defined
    base = result.benchmark
    found = calc_metrics(result.equity, closed, start, bench_ret=base, nullable_sortino=True)
    active = daily_returns(result.equity, start) - base.to_numpy()
    lost = any(t.pnl < 0 for t in closed)
    none_closed = "No trade was closed."
    out.put("final_value", found["final_value"])
    out.put("sortino", found["sortino"], "No day lost money, so there is no loss to divide by.")
    fell = out.values["max_drawdown"]
    out.put("calmar", found["calmar"] if fell else None, "The value never fell.")
    out.put("trade_count", len(closed))
    out.put("win_rate", found["win_rate"] if closed else None, none_closed)
    out.put(
        "profit_factor",
        found["profit_factor"] if lost else None,
        "No trade lost money." if closed else none_closed,
    )
    out.put("benchmark_return", found["benchmark_return"])
    out.put("excess_return", found["excess_return"])
    out.put(
        "information_ratio",
        found["information_ratio"] if len(active) > 1 and active.std(ddof=1) > FLAT else None,
        "The run and the benchmark moved alike every day.",
    )
    return out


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


def _lookahead_warnings(lookahead: list[Lookahead] | None) -> list[str]:
    if lookahead is None:
        return ["Nobody checked yet whether this strategy uses prices from the future."]
    if not lookahead:
        return []
    first = min(lookahead, key=lambda found: found.day)
    return [
        f"This strategy reads the future, so its result means nothing. Its choice on {first.day} "
        f"changed with later prices: {', '.join(first.symbols)}."
    ]


def _concentrated(result: RunResult) -> list[str]:
    """A profit that rests on one stock or one month is closer to luck than to a rule."""
    profit = float(result.equity.iloc[-1]) - result.starting_cash
    if profit <= 0:
        return []
    out = []
    for made, what in ((by_stock(result), "one stock"), (by_month(result), "one month")):
        best = max(made, key=made.__getitem__, default=None)
        if best is not None and made[best] >= HALF * profit:
            rest = profit - made[best]
            out.append(
                f"Half of the profit or more came from {what}, {best}. Without it the result is "
                f"{rest:+,.0f} rupees instead of {profit:+,.0f}."
            )
    return out


def _charge_warnings(result: RunResult) -> list[str]:
    if not result.fills:
        return []
    if result.versions.charges.endswith("-zero"):
        return ["Charges are turned off, so the net result is too good."]
    if not result.versions.charges.startswith("NSE-"):
        return [
            f"Charges are one fixed set of rates ({result.versions.charges}) for the whole period, "
            "not the dated ones."
        ]
    names = {"dp_per_sell": "the depository charge", "rounding": "how amounts are rounded"}
    unsure = [names.get(name, name) for name, source in SOURCES.items() if not source.confirmed]
    if not unsure:
        return []
    return [f"Not confirmed from an official source: {', '.join(unsure)}. Charges may be off."]


def _warnings(result: RunResult, traded: int, closed: int, refused: Counter[str]) -> list[str]:
    out = []
    filled, after = len(result.fills), len(result.equity) - traded
    if result.stopped_on is not None:
        out.append(
            f"A risk limit stopped trading on {result.stopped_on}. Nothing was bought or sold "
            "after that day, as in paper trading until a person releases the stop."
        )
    if after:
        out[-1] += (
            f" The figures end on that day. The {after} sessions after it, with what was still "
            "held, count only in the whole period."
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
    out += _charge_warnings(result)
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
    if closed < FEW_TRADES:
        out.append(f"Only {closed} trades were closed, too few to tell skill from luck.")
    if traded < YEAR:
        out.append(f"The test covers {traded} sessions, less than a year.")
    out += _concentrated(result)
    if refused:
        out.append(f"{sum(refused.values())} orders were not placed. The report lists the reasons.")
    return out
