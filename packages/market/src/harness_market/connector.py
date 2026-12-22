"""Chat and REST tools over the live feed. All read-only."""

from __future__ import annotations

from collections.abc import Iterable

from harness.tools import Health, Tool, ToolError, ToolInput, ToolResult
from pydantic import Field

from harness_market.bars import resample
from harness_market.feed import MarketFeed
from harness_market.ids import InstrumentId
from harness_market.session import IST
from harness_market.types import Quality


class LiveQuoteInput(ToolInput):
    symbol: str = Field(min_length=1, max_length=32, description="Stock symbol, such as INFY.")
    exchange: str = Field(default="NSE", pattern="^(NSE|BSE)$")


class IntradayInput(LiveQuoteInput):
    limit: int = Field(default=60, ge=1, le=400, description="Most bars to return, newest last.")
    interval: str = Field(default="1m", pattern="^(1m|5m|15m|1h)$", description="Bar length.")


class LiveMarketConnector:
    name = "live"
    title = "Live prices"

    def __init__(self, feed: MarketFeed) -> None:
        self._feed = feed

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="get_live_quote",
                description="The newest price of one stock, with its age. Say so when it is "
                "stale or sample data.",
                input_model=LiveQuoteInput,
                handler=self._quote,
            ),
            Tool(
                name="get_intraday_bars",
                description="Today's prices for one stock in 1m, 5m, 15m or 1h bars.",
                input_model=IntradayInput,
                handler=self._intraday,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        health = self._feed.health()
        if not health["connected"]:
            return Health.DEGRADED, "The price feed is not connected."
        if problem := self._feed.problem():
            return Health.DEGRADED, problem
        if not health["recording"] and self._feed.store is not None:
            return Health.DEGRADED, "Prices are streaming but not being saved."
        kind = "Sample prices" if health["synthetic"] else "Live prices"
        return Health.OK, f"{kind} from {health['source']}."

    def _instrument(self, args: LiveQuoteInput) -> InstrumentId:
        try:
            return InstrumentId.of(args.symbol, args.exchange)
        except ValueError as error:
            raise ToolError(str(error)) from None

    async def _quote(self, args: LiveQuoteInput) -> ToolResult:
        instrument = self._instrument(args)
        quote = self._feed.hub.latest.get(instrument)
        if quote is None:
            raise ToolError(f"No live price has arrived for {instrument}.")
        stale = self._feed.is_stale(instrument)
        quality = self._feed.quality(instrument)
        when = quote.exchange_ts.astimezone(IST)
        summary = (
            f"{instrument.symbol} is at ₹{quote.price:,.2f} "
            f"as of {when:%H:%M:%S} IST, {when:%d %b %Y}."
        )
        if stale:
            summary += " This price is stale."
        elif quality is Quality.SUSPECT:
            summary += " This price is suspect: check it before relying on it."
        return ToolResult(
            summary=summary,
            data={**quote.as_json(), "stale": stale, "quality": quality.value},
            source=quote.source,
            as_of=quote.exchange_ts.isoformat(),
            synthetic=self._feed.source.synthetic,
        )

    async def _intraday(self, args: IntradayInput) -> ToolResult:
        instrument = self._instrument(args)
        bars = self._feed.builder.current(instrument)
        if bars and args.interval != "1m":
            minutes = 60 if args.interval == "1h" else int(args.interval[:-1])
            bars = resample(bars, minutes, self._feed.gate.calendar)
        bars = bars[-args.limit :]
        if not bars:
            raise ToolError(f"No bars yet today for {instrument}.")
        return ToolResult(
            summary=f"{len(bars)} {args.interval} bars for {instrument.symbol}, "
            f"last close ₹{bars[-1].close:,.2f}.",
            data={"instrument": instrument, "bars": [b.as_json() for b in bars]},
            source=bars[-1].source,
            as_of=bars[-1].start.isoformat(),
            synthetic=self._feed.source.synthetic,
        )
