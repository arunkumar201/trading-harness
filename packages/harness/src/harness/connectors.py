"""The three built-in services: market data, research and paper trading."""

from __future__ import annotations

import asyncio
import inspect
import math
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextlib import suppress
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field

from harness.abroad import MarketAbroad
from harness.domain import RUPEES
from harness.market import (
    DataMeta,
    Instrument,
    MarketDataProvider,
    OverviewData,
    market_overview,
)
from harness.markets import currency_of, market_abroad
from harness.money import amount_text
from harness.paper import AccountSnapshot, OrderRefused, OrderTicket, OrderView, PaperAccount
from harness.regime import FIRST_DAY, MarketRegime, market_regime
from harness.research import BacktestReport, BacktestSpec, factor_ic, run_backtest
from harness.sectors import sector_key
from harness.tools import Effect, Health, Tool, ToolError, ToolInput, ToolResult

STALE_AFTER_DAYS = 5
OnRun = Callable[[BacktestReport], Awaitable[str | None] | str | None]
OnChange = Callable[[PaperAccount], Awaitable[None] | None]


def _result(summary: str, data: dict[str, Any], meta: DataMeta) -> ToolResult:
    return ToolResult(
        summary=summary,
        data=data,
        source=meta.source,
        as_of=meta.as_of.isoformat() if meta.as_of else None,
        synthetic=meta.synthetic,
    )


def _json(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


def _percent(fraction: float | None) -> str:
    return "unknown" if fraction is None else f"{fraction * 100:.1f}%"


async def _provider_status(provider: MarketDataProvider) -> tuple[Health, str]:
    try:
        meta = await asyncio.to_thread(provider.meta)
    except ToolError as exc:
        return Health.NOT_CONFIGURED, str(exc)
    detail = f"{meta.source}, up to {meta.as_of}."
    if meta.as_of is None or (date.today() - meta.as_of).days > STALE_AFTER_DAYS:
        return Health.DEGRADED, f"{detail} That is more than {STALE_AFTER_DAYS} days old."
    return Health.OK, detail


# --- market -----------------------------------------------------------------------------------


class ListInstrumentsInput(ToolInput):
    query: str | None = Field(
        default=None, max_length=60, description="Part of a symbol or company name."
    )
    sector: str | None = Field(
        default=None, max_length=40, description="Only this sector, such as IT or Banks."
    )
    limit: int = Field(default=100, ge=1, le=5000, description="Most stocks to return.")


class PriceHistoryInput(ToolInput):
    symbol: str = Field(min_length=1, max_length=32, description="Stock symbol.")
    days: int = Field(
        default=180, ge=1, le=7300, description="Calendar days back from the newest price."
    )


class OverviewInput(ToolInput):
    """Takes no arguments."""


class RegimeInput(ToolInput):
    as_of: date | None = Field(
        default=None,
        ge=FIRST_DAY,
        description="Judge the market as it stood on this day, YYYY-MM-DD. Leave empty for now.",
    )


class MarketConnector:
    """Prices, the stock list and the state of the market."""

    name = "market"
    title = "Market data"

    def __init__(
        self,
        provider: MarketDataProvider,
        sectors: Mapping[str, str] | None = None,
        abroad: Callable[[], Awaitable[Mapping[str, MarketAbroad]]] | None = None,
    ) -> None:
        """``sectors`` names the sector of a stock whose price source leaves it blank. ``abroad``
        gives the markets outside India that whoever asks has open, by code."""
        self._provider = provider
        self._sectors = sectors or {}
        self._abroad = abroad

    async def _open_abroad(self) -> Mapping[str, MarketAbroad]:
        return {} if self._abroad is None else await self._abroad()

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="list_instruments",
                description="List the stocks that have prices here, with name and sector. "
                "Use it to find a symbol, or with a sector to show its stocks with their last "
                "close and move.",
                input_model=ListInstrumentsInput,
                handler=self._list_instruments,
            ),
            Tool(
                name="get_price_history",
                description="Daily open, high, low, close and volume for one stock, in INR. A "
                "share on NYSE or NASDAQ is in USD, where there are any.",
                input_model=PriceHistoryInput,
                handler=self._price_history,
            ),
            Tool(
                name="get_market_overview",
                description="The newest session at a glance: how many stocks rose and fell, "
                "sector moves, the biggest movers and an equal-weight index.",
                input_model=OverviewInput,
                handler=self._overview,
            ),
            Tool(
                name="get_market_regime",
                description="Whether the market is bullish, bearish, sideways or volatile, with "
                "the trend and volatility behind it. Volatile wins over a trend; unknown means "
                "too little history. It describes past prices and is not a forecast.",
                input_model=RegimeInput,
                handler=self._regime,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        return await _provider_status(self._provider)

    async def _list_instruments(self, args: ListInstrumentsInput) -> ToolResult:
        # In a thread, because the first read of a real price store can take seconds.
        found = [
            i
            if i.sector.strip()
            else i.model_copy(update={"sector": self._sectors[i.symbol]})
            if i.symbol in self._sectors
            else i
            for i in await asyncio.to_thread(self._provider.instruments)
        ]
        for market in (await self._open_abroad()).values():
            found += market.instruments()
        if args.query:
            text = args.query.strip().lower()
            found = [i for i in found if text in i.symbol.lower() or text in i.name.lower()]
        if args.sector:
            indian = [i for i in found if market_abroad(i.symbol) is None]
            return await asyncio.to_thread(self._sector, args.sector, indian, args.limit)
        shown = found[: args.limit]
        meta = self._provider.meta()
        summary = f"{len(found)} stocks match."
        if len(shown) < len(found):
            summary += f" Showing the first {len(shown)}."
        return _result(
            summary, {"instruments": [_json(i) for i in shown], "meta": _json(meta)}, meta
        )

    def _sector(self, asked: str, stocks: list[Instrument], limit: int) -> ToolResult:
        """The stocks of one sector, each with its last close and move."""
        meta = self._provider.meta()
        key = sector_key(asked)
        found = [i for i in stocks if sector_key(i.sector) == key]
        if not found:
            known = sorted({i.sector for i in stocks if i.sector.strip()})
            summary = (
                f"No stock here is marked as {asked.strip()}. The sectors are {', '.join(known)}."
                if known
                else "The prices here don't say which sector a stock is in."
            )
            return _result(
                summary, {"instruments": [], "sectors": known, "meta": _json(meta)}, meta
            )
        shown = found[:limit]
        since = self._provider.last_session() - timedelta(days=14)
        close = self._provider.panel([i.symbol for i in shown], start=since)["close"].to_numpy()
        before = close[-2] if len(close) > 1 else close[-1] * math.nan
        moves = (close[-1] / before - 1) * 100
        rows = [
            {**_json(i), "close": _known(last), "change_pct": _known(move)}
            for i, last, move in zip(shown, close[-1].tolist(), moves.tolist(), strict=True)
        ]
        summary = f"{len(found)} stocks here are marked as {found[0].sector}."
        if len(shown) < len(found):
            summary += f" Showing the first {len(shown)}."
        return _result(summary, {"instruments": rows, "meta": _json(meta)}, meta)

    async def _price_history(self, args: PriceHistoryInput) -> ToolResult:
        symbol = args.symbol.strip().upper()
        abroad = market_abroad(symbol)
        market = None if abroad is None else (await self._open_abroad()).get(abroad.code)

        def read() -> ToolResult:
            source = market or self._provider
            since = source.last_session() - timedelta(days=args.days)
            bars, meta = source.bars(symbol, start=since)
            first, last = bars[0], bars[-1]
            change = (last.close / first.close - 1.0) * 100.0 if first.close else 0.0
            price = amount_text(last.close, currency_of(symbol))
            summary = (
                f"{symbol} closed at {price} on {last.date}, {change:+.1f}% since {first.date}."
            )
            data = {"symbol": symbol, "bars": [_json(b) for b in bars], "meta": _json(meta)}
            return _result(summary, data, meta)

        return await asyncio.to_thread(read)

    async def _overview(self, args: OverviewInput) -> ToolResult:
        overview = await asyncio.to_thread(market_overview, self._provider)
        return _result(_overview_summary(overview), _json(overview), overview.meta)

    async def _regime(self, args: RegimeInput) -> ToolResult:
        found = await asyncio.to_thread(market_regime, self._provider, args.as_of)
        return _result(_regime_summary(found), _json(found), found.meta)


def _known(value: float) -> float | None:
    return round(value, 2) if math.isfinite(value) else None


def _overview_summary(overview: OverviewData) -> str:
    breadth = overview.breadth
    text = f"{breadth.advances} stocks rose and {breadth.declines} fell on {overview.meta.as_of}."
    if len(overview.sectors) > 1:
        best, worst = overview.sectors[0], overview.sectors[-1]
        text += (
            f" Best sector: {best.sector} ({best.change_pct:+.2f}%). "
            f"Worst: {worst.sector} ({worst.change_pct:+.2f}%)."
        )
    return text


def _regime_summary(found: MarketRegime) -> str:
    if found.trend_pct is None:
        return f"The market regime is unknown: only {found.sessions} sessions of history."
    side = "above" if found.trend_pct >= 0 else "below"
    return (
        f"The market was {found.state} on {found.meta.as_of}: the index is "
        f"{abs(found.trend_pct):.1f}% {side} its 100-session average, and daily volatility is "
        f"{found.volatility_pct:.2f}% against a usual {found.usual_volatility_pct:.2f}%."
    )


# --- research ---------------------------------------------------------------------------------


class FactorICInput(ToolInput):
    factor: str = Field(
        min_length=2,
        max_length=40,
        description="An Alpha158 factor: a name and a window of 5, 10, 20, 30 or 60, such as "
        "roc20 (past price over price), ma60, std20, rsv10, beta30, corr20 or vma5.",
    )
    horizon: int = Field(
        default=5, ge=1, le=60, description="Sessions over which the following return is measured."
    )
    symbols: list[str] | None = Field(
        default=None, description="At least 5 stocks. Leave empty for the whole universe."
    )
    start: date | None = Field(default=None, description="First day, YYYY-MM-DD.")
    end: date | None = Field(default=None, description="Last day, YYYY-MM-DD.")


class ResearchConnector:
    """Backtests and factor tests.

    ``on_run`` is called with every backtest report, for example to save it. It may be async. If it
    returns an id, the tool's data carries it as ``run_id``.
    """

    name = "research"
    title = "Research"

    def __init__(self, provider: MarketDataProvider, on_run: OnRun | None = None) -> None:
        self._provider = provider
        self._on_run = on_run

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="run_backtest",
                description="Quickly test a simple long-only strategy on past prices, after Indian "
                "charges and slippage, against an equal-weight benchmark. Trades happen at the "
                "next session's close, in parts of shares and without risk limits. Pass on the "
                "warnings with the result.",
                input_model=BacktestSpec,
                handler=self._run_backtest,
            ),
            Tool(
                name="get_factor_ic",
                description="Measure whether a factor ranked stocks by their next return (rank "
                "IC). Judge it by t_stat_non_overlapping, not t_stat.",
                input_model=FactorICInput,
                handler=self._factor_ic,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        return await _provider_status(self._provider)

    async def _run_backtest(self, spec: BacktestSpec) -> ToolResult:
        report = await asyncio.to_thread(run_backtest, self._provider, spec)
        run_id = None
        if self._on_run is not None:
            saved = self._on_run(report)
            run_id = await saved if inspect.isawaitable(saved) else saved
        numbers = report.metrics
        base = report.equity[-1].benchmark
        base_return = None if base is None else base / spec.initial_capital - 1.0
        net_return = (
            None
            if numbers.final_net_value is None
            else numbers.final_net_value / spec.initial_capital - 1.0
        )
        summary = (
            "Quick estimate without risk limits. "
            f"{spec.strategy.replace('_', ' ').capitalize()} from {report.equity[0].date} to "
            f"{report.equity[-1].date} returned {_percent(net_return)} after costs, against "
            f"{_percent(base_return)} for holding every stock equally. "
            f"Worst fall: {_percent(numbers.net_max_drawdown)}."
        )
        return _result(summary, {"run_id": run_id, **_json(report)}, report.meta)

    async def _factor_ic(self, args: FactorICInput) -> ToolResult:
        report = await asyncio.to_thread(
            factor_ic,
            self._provider,
            args.factor,
            horizon=args.horizon,
            symbols=args.symbols,
            start=args.start,
            end=args.end,
        )
        t_stat = report.t_stat_non_overlapping
        clear = t_stat is not None and abs(t_stat) >= 3.0
        summary = (
            f"{args.factor} had an average rank IC of {report.ic_mean} over {args.horizon} "
            f"sessions, with a t-stat of {t_stat} on {report.observations_non_overlapping} "
            f"separate periods. That is {'unlikely to be' if clear else 'easily'} chance."
        )
        return _result(summary, _json(report), report.meta)


# --- paper trading ----------------------------------------------------------------------------


class PaperAccountInput(ToolInput):
    """Takes no arguments."""


class CancelOrderInput(ToolInput):
    order_id: str = Field(
        min_length=1, max_length=64, description="Id of the waiting order, from get_paper_account."
    )


class PaperConnector:
    """The paper account. It has no way to place a real order.

    Its tools can draft and cancel, but none can place an order, change a limit or start trading
    again. Those belong to a logged-in person.

    ``on_change`` is called after every change, for example to save the account and the events it
    takes from ``account.drain_events()``. It may be async. If it fails, the change is undone, so
    memory and storage can't drift apart. Without it nothing is saved and the events are dropped.
    """

    name = "paper"
    title = "Paper trading"

    def __init__(self, account: PaperAccount, on_change: OnChange | None = None) -> None:
        self.account = account
        self._on_change = on_change
        self._lock = asyncio.Lock()

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="get_paper_account",
                description="The paper trading account: cash, positions, orders, profit and "
                "loss, limits and whether trading is stopped. No real money.",
                input_model=PaperAccountInput,
                handler=self._get_account,
            ),
            Tool(
                name="draft_paper_order",
                description="Check a simulated order and draft it for the person to confirm. "
                "It places nothing. No real money. Only use it when the person asked for this "
                "exact order.",
                input_model=OrderTicket,
                handler=self._draft,
                effect=Effect.SIMULATE,
            ),
            Tool(
                name="cancel_paper_order",
                description="Cancel a waiting order in the paper account.",
                input_model=CancelOrderInput,
                handler=self._cancel,
                effect=Effect.SIMULATE,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        health, detail = await _provider_status(self.account.provider)
        if health in (Health.OK, Health.DEGRADED):
            snapshot = await self.read(lambda account: account.snapshot())
            if snapshot.trading_state != "ACTIVE":
                return Health.DEGRADED, _state_sentence(snapshot)
            detail = f"Simulated orders only. Prices: {detail}"
        return health, detail

    async def read[T](self, action: Callable[[PaperAccount], T]) -> T:
        """Run ``action`` on the account while nothing else can change it."""
        async with self._lock:
            # Load any new prices off the event loop first; after that the account is quick.
            await asyncio.to_thread(self.account.provider.last_session)
            return action(self.account)

    async def change[T](self, action: Callable[[PaperAccount], T]) -> T:
        """Like :meth:`read`, for actions that change the account. Calls ``on_change``."""
        async with self._lock:
            # A price source that is down must not stop a cancel or the kill switch. Anything
            # that does need prices will ask again and fail.
            with suppress(ToolError, OSError):
                await asyncio.to_thread(self.account.provider.last_session)
            if self._on_change is None:
                result = action(self.account)
                self.account.drain_events()
                return result
            before, pending = self.account.to_state(), self.account.pending_events
            try:
                result = action(self.account)
                saved = self._on_change(self.account)
                if inspect.isawaitable(saved):
                    await saved
            except BaseException:  # including a cancelled request
                self.account.restore(before, pending)
                raise
            return result

    async def _get_account(self, args: PaperAccountInput) -> ToolResult:
        snapshot = await self.read(lambda account: account.snapshot())
        summary = _worth(snapshot)
        if snapshot.trading_state != "ACTIVE":
            summary += f" {_state_sentence(snapshot)}"
        return self._paper_result(summary, _json(snapshot))

    async def _draft(self, ticket: OrderTicket) -> ToolResult:
        preview = await self.read(lambda account: account.preview(ticket))
        if not preview.allowed:
            raise OrderRefused(preview.reason_code or "", preview.reason or "")
        shown = _json(preview)
        draft = {name: shown[name] for name in ("ticket", "estimated_value", "estimated_charges")}
        if preview.currency != RUPEES:
            draft["currency"] = preview.currency
        summary = (
            f"Draft paper order, not placed: {ticket.side.lower()} {ticket.quantity} "
            f"{ticket.symbol.strip().upper()}, about "
            f"{amount_text(preview.estimated_value, preview.currency)} plus "
            f"{amount_text(preview.estimated_charges, preview.currency)} in charges. "
            "The person must confirm it, and it then waits for the next price that can fill it."
        )
        return self._paper_result(summary, {"draft": draft})

    async def cancel(self, order_id: str) -> OrderView:
        return await self.change(lambda account: account.cancel_order(order_id))

    async def _cancel(self, args: CancelOrderInput) -> ToolResult:
        order = await self.cancel(args.order_id)
        summary = (
            f"Paper order cancelled ({order.side.lower()} {order.quantity} {order.symbol}). "
            f"{order.reason}"
        )
        return self._paper_result(summary, {"order": _json(order)})

    def _paper_result(self, summary: str, data: dict[str, Any]) -> ToolResult:
        result = _result(summary, data, self.account.provider.meta())
        result.source = f"Paper account on {result.source}"
        return result


def _worth(snapshot: AccountSnapshot) -> str:
    held = f"{len(snapshot.positions)} positions"
    if snapshot.total is None:
        profit = snapshot.equity - snapshot.starting_cash
        return (
            f"The paper account is worth ₹{snapshot.equity:,.2f} ({profit:+,.2f} since the start), "
            f"with ₹{snapshot.cash:,.2f} in cash and {held}."
        )
    cash = " and ".join(amount_text(b.cash, b.currency) for b in snapshot.balances)
    rates = ", ".join(f"{r.rate:f} for one {r.currency}" for r in snapshot.total.rates)
    return (
        f"The paper account is worth ₹{snapshot.total.equity:,.2f} in all, with dollars counted at "
        f"₹{rates}. It has {cash} in cash and {held}."
    )


def _state_sentence(snapshot: AccountSnapshot) -> str:
    what = "Trading is stopped" if snapshot.trading_state == "HALTED" else "Only sells are allowed"
    return f"{what}: {snapshot.trading_state_reason}"


__all__ = ["MarketConnector", "PaperConnector", "ResearchConnector"]
