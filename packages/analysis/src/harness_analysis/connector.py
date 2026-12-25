"""The service's read-only tools for the chat agent and the API."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from harness.tools import Health, Tool, ToolInput, ToolResult
from pydantic import Field

from harness_analysis.score import SIGNAL_WORDS, Signal
from harness_analysis.service import AnalysisService
from harness_analysis.types import Analysis

NOT_ADVICE = "This is a technical reading of past prices, not a forecast or advice."


class SymbolInput(ToolInput):
    symbol: str = Field(
        min_length=1, max_length=40, description="Stock symbol, such as INFY or BSE:INFY."
    )


class ScanInput(ToolInput):
    signal: Signal | None = Field(default=None, description="Only stocks with this signal.")
    order: Literal["highest", "lowest"] = Field(default="highest", description="By score.")
    limit: int = Field(default=10, ge=1, le=100)


class EventsInput(ToolInput):
    symbol: str | None = Field(default=None, max_length=40, description="Only this stock.")
    limit: int = Field(default=20, ge=1, le=100)


def _words(value: str) -> str:
    return value.replace("_", " ")


def describe_price(a: Analysis) -> str:
    symbol = a.instrument.partition(":")[2]
    change = "" if a.change_pct is None else f" ({a.change_pct:+.2f}%)"
    when = {"live": "now", "stale": "at the last update", "closed": f"on {a.session}"}[a.status]
    return f"{symbol} is {a.price:.2f}{change} {when}."


def describe(a: Analysis) -> str:
    text = describe_price(a)
    t = a.technicals
    if t is None:
        return f"{text} There is too little history to score it."
    text += f" Score {t.score}/100: {SIGNAL_WORDS[t.signal]}, trend {_words(t.trend)}."
    if t.risks:
        text += f" Main risk: {t.risks[0]}"
    elif t.reasons:
        text += f" {t.reasons[0]}"
    if a.patterns:
        newest = a.patterns[0]  # the engine puts the newest first
        text += (
            f" Newest candlestick pattern: {newest.name} ({newest.direction}, on {newest.date})."
        )
    return text


class _Reads:
    def __init__(self, service: AnalysisService) -> None:
        self._service = service

    async def status(self) -> tuple[Health, str]:
        service = self._service
        now = [service.engine.status_of(name) for name in service.engine.instruments()]
        if service.feed_error:
            return Health.DOWN, service.feed_error
        kind = "made-up sample prices" if service.provider.synthetic else "live prices"
        if live := now.count("live"):
            return Health.OK, f"Following {live} of {len(now)} stocks on {kind}."
        if late := now.count("stale"):
            return Health.DEGRADED, f"No price for {late} stocks lately. The feed may have stopped."
        if service.feed_running:
            return Health.OK, f"Waiting for {kind}. Figures are for the last finished day."
        return Health.DEGRADED, "No live prices. Figures are for the last finished day."

    def _result(self, summary: str, data: dict[str, object], views: list[Analysis]) -> ToolResult:
        synthetic = any(v.synthetic for v in views) or self._service.provider.synthetic
        times = [v.price_time or v.session for v in views]
        source = "Sample prices" if synthetic else self._service.provider.name
        return ToolResult(
            summary=summary,
            data=data,
            source=source,
            as_of=max(t.isoformat() for t in times) if times else None,
            synthetic=synthetic,
        )


class QuoteConnector(_Reads):
    """The newest price. Always there, also when the analysis is switched off."""

    name = "quotes"
    title = "Newest prices"

    def tools(self) -> Iterable[Tool]:
        return [
            Tool(
                "get_quote",
                "The newest price of one NSE or BSE stock, with its change since the last close, "
                "the day's open, high, low and volume, and whether it is live. Use this when only "
                "the price is asked for.",
                SymbolInput,
                self._quote,
            ),
        ]

    async def _quote(self, args: SymbolInput) -> ToolResult:
        view = self._service.engine.view(await self._service.ensure(args.symbol))
        fields = {
            "instrument",
            "status",
            "session",
            "price_time",
            "price",
            "change_pct",
            "open",
            "high",
            "low",
            "volume_traded",
        }
        data = view.model_dump(mode="json", include=fields)
        symbol = view.instrument.partition(":")[2]
        return self._result(describe_price(view), {"symbol": symbol, **data}, [view])


class AnalysisConnector(_Reads):
    name = "analysis"
    title = "Real-time analysis"

    def tools(self) -> Iterable[Tool]:
        return [
            Tool(
                "get_live_analysis",
                "Up-to-the-second technical analysis of one NSE or BSE stock: price, score out "
                "of 100, trend, moving averages, MACD, RSI, volume against usual, support, "
                "resistance, VWAP and candlestick patterns. Not a forecast or advice.",
                SymbolInput,
                self._one,
            ),
            Tool(
                "scan_live_analysis",
                "Rank the watched stocks by their current technical score, strongest or weakest "
                "first, optionally only one signal.",
                ScanInput,
                self._scan,
            ),
            Tool(
                "get_analysis_events",
                "Recent changes in the live analysis: a new reading, a 20-day breakout, a move "
                "across the 20-day average or unusual volume.",
                EventsInput,
                self._events,
            ),
        ]

    async def _one(self, args: SymbolInput) -> ToolResult:
        name = await self._service.ensure(args.symbol)
        view = self._service.engine.view(name)
        return self._result(
            f"{describe(view)} {NOT_ADVICE}", {"analysis": view.model_dump(mode="json")}, [view]
        )

    async def _scan(self, args: ScanInput) -> ToolResult:
        engine = self._service.engine
        # A BSE listing is there once somebody looked at it. Its company is ranked by the NSE one.
        views = [engine.view(n) for n in engine.instruments() if not n.startswith("BSE:")]
        scored = [
            (v, v.technicals)
            for v in views
            if v.technicals and args.signal in (None, v.technicals.signal)
        ]
        scored.sort(key=lambda pair: pair[1].score, reverse=args.order == "highest")
        rows = [
            {
                "instrument": v.instrument,
                "price": v.price,
                "change_pct": v.change_pct,
                "score": t.score,
                "signal": t.signal,
                "trend": t.trend,
                "status": v.status,
            }
            for v, t in scored[: args.limit]
        ]
        listed = ", ".join(
            f"{v.instrument.partition(':')[2]} {t.score}" for v, t in scored[: min(args.limit, 5)]
        )
        what = f"with {SIGNAL_WORDS[args.signal]}" if args.signal else f"{args.order} score first"
        summary = (
            f"{len(scored)} of {len(views)} watched stocks, {what}: {listed}. {NOT_ADVICE}"
            if rows
            else f"None of the {len(views)} watched stocks match."
        )
        moves = [v.change_pct for v in views if v.change_pct is not None]
        breadth = {
            "advances": sum(m > 0 for m in moves),
            "declines": sum(m < 0 for m in moves),
        }
        return self._result(summary, {"rows": rows, "breadth": breadth}, views)

    async def _events(self, args: EventsInput) -> ToolResult:
        name = await self._service.ensure(args.symbol) if args.symbol else None
        events = self._service.engine.events(name, limit=args.limit)
        summary = (
            f"{len(events)} recent changes. Newest: {events[-1].message}"
            if events
            else "Nothing has changed in the live analysis yet."
        )
        views = [self._service.engine.view(e.instrument) for e in events[-1:]]
        return self._result(summary, {"events": [e.model_dump(mode="json") for e in events]}, views)
