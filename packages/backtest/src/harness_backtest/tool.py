"""The replay as a read-only tool for the chat and the API."""

from __future__ import annotations

import asyncio
from typing import Any

from harness.market import MarketDataProvider
from harness.research import BacktestSpec, StrategySpec
from harness.tools import Tool, ToolError, ToolResult

from harness_backtest.engine import run_backtest
from harness_backtest.replay import charged, sessions
from harness_backtest.report import build_report
from harness_backtest.spec_run import STRATEGIES
from harness_backtest.version_check import check_version


def replay_tool(provider: MarketDataProvider) -> Tool:
    """``replay_backtest`` on ``provider``. It uses an account of its own, never the paper one."""

    async def handle(spec: StrategySpec) -> ToolResult:
        return await asyncio.to_thread(_replay, provider, spec)

    return Tool(
        name="replay_backtest",
        description="Test a simple long-only strategy on past prices order by order, through the "
        "paper account's own rules: its risk limits, circuit bands, cash checks and the charges of "
        "each day. Slower and stricter than run_backtest. Use it to see what paper trading would "
        "have done. Pass on the warnings with the result.",
        input_model=StrategySpec,
        handler=handle,
    )


def _replay(provider: MarketDataProvider, spec: StrategySpec) -> ToolResult:
    if spec.symbols is not None:
        if not spec.symbols:
            raise ToolError("There are no stocks to test.")
        provider.panel(spec.symbols, end=spec.end)  # names a stock that has no prices
    days = charged(sessions(provider, spec.start, spec.end))
    if len(days) < 2:
        raise ToolError("There are too few sessions of prices in that date range.")
    strategy = STRATEGIES.get(spec.strategy)
    result = run_backtest(
        provider,
        strategy.make(BacktestSpec(**spec.model_dump())),
        start=spec.start,
        end=spec.end,
        starting_cash=spec.initial_capital,
        slippage_bps=spec.slippage_bps,
    )
    # Other calls may be reading the same prices in another thread.
    report = build_report(result, lookahead=check_version(provider, strategy, shared=True))
    # The chat cuts long data off at the end, so the daily values go last.
    equity = report.pop("equity")
    warnings = report.pop("warnings")
    metrics = report.pop("metrics")
    data = {
        "spec": spec.model_dump(mode="json"),
        "metrics": metrics,
        "warnings": warnings,
        **report,
        "equity": equity,
    }
    return ToolResult(
        summary=_summary(spec, report, metrics),
        data=data,
        source=result.source,
        as_of=days[-1].isoformat(),
        synthetic=result.synthetic,
    )


def _summary(spec: StrategySpec, report: dict[str, Any], metrics: dict[str, Any]) -> str:
    refused = sum(report["orders_refused"].values())
    text = (
        f"{spec.strategy.replace('_', ' ').capitalize()} replayed through the paper account from "
        f"{report['from']} to {report['to']} returned {_percent(metrics['total_return'])} after "
        f"charges, against {_percent(metrics['benchmark_return'])} for holding every stock "
        f"equally. Worst fall: {_percent(metrics['max_drawdown'])}. "
        f"Orders: {report['orders_filled']} filled, {refused} refused."
    )
    if report["stopped_on"] is not None:
        text += f" A risk limit stopped trading on {report['stopped_on']}."
    if (whole := report["whole_period"]) is not None:
        text += (
            f" Up to {whole['to']}, with what was still held, it returned "
            f"{_percent(whole['metrics']['total_return'])}."
        )
    return text


def _percent(fraction: float | None) -> str:
    return "unknown" if fraction is None else f"{fraction * 100:.1f}%"
