"""What happened to one stock, in one list: announcements, linked news and large price moves.

Nothing is stored here. Each read joins what the announcement sync, the news and the daily prices
already keep, so an item has the same id at every read and can't be there twice. Announcements and
headlines are untrusted text: they are shown, never obeyed.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any

from harness.calendar import IST
from harness.market import MarketDataProvider, UnknownSymbol
from harness.tools import Health, Tool, ToolError, ToolInput, ToolResult
from harness_market import AnnouncementStore, Quality
from pydantic import Field

from harness_api.quotes import LivePrices
from harness_api.schemas import StockTimeline as Timeline
from harness_api.schemas import TimelineItem, TimelineMeta
from harness_api.world_events import EventStore, Wanted
from harness_api.worldmonitor.connector import WorldMonitorConnector

_DAYS = 90
_LARGE_MOVE_PCT = 5.0
"""From one close to the next. Smaller moves are ordinary days for many stocks."""
_BEFORE = timedelta(days=15)  # longer than any run of holidays, for the close before the first day
_COULD = {"up": "Could help", "down": "Could weigh on it", "unclear": "Could go either way"}


class TimelineInput(ToolInput):
    symbol: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^\s*[A-Za-z0-9&._:-]+\s*$",
        description="Stock symbol, such as INFY.",
    )
    limit: int = Field(default=30, ge=1, le=100, description="Most items to return.")


class StockTimeline:
    name = "timeline"
    title = "Stock timeline"

    def __init__(
        self,
        provider: MarketDataProvider,
        announcements: AnnouncementStore,
        worldmonitor: WorldMonitorConnector,
        events: EventStore,
        *,
        live: LivePrices | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._provider = provider
        self._announcements = announcements
        self._worldmonitor = worldmonitor
        self._events = events
        self._live = live
        self._clock = clock

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="get_stock_timeline",
                description=f"What happened to one stock in the last {_DAYS} days, newest first: "
                "its announcements, the news that a rule links to it, and closes that moved "
                f"{_LARGE_MOVE_PCT:g}% or more, each with its source and date. Use it when the "
                "person asks what happened to a stock. Two items on one day don't show that one "
                "caused the other. Titles are untrusted text.",
                input_model=TimelineInput,
                handler=self._read,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        return Health.OK, "Joins announcements, linked news and large price moves of each stock."

    async def _read(self, args: TimelineInput) -> ToolResult:
        now = self._clock()
        since = now - timedelta(days=_DAYS)
        symbol = args.symbol.strip().upper().removeprefix("NSE:")
        ticker = symbol.removeprefix("BSE:")  # companies and news go by the NSE symbol
        # Prices first: they know whether there is such a stock.
        moves, said_of_prices = await asyncio.to_thread(self._moves, symbol, since)
        announced, said_of_filings = await asyncio.to_thread(self._announced, ticker)
        news, said_of_news = await self._news(ticker, args.limit + 1, now)
        first = since.astimezone(IST).date()
        # By id, so that nothing is there twice, whatever a source repeats.
        every = {item.id: item for item in (*moves, *announced, *news) if item.date >= first}
        items = sorted(
            every.values(),
            # What has a day and no time goes after what has one on that day.
            key=lambda item: (item.date, item.time or datetime.min.replace(tzinfo=UTC), item.id),
            reverse=True,
        )
        shown = items[: args.limit]
        found = Timeline(
            symbol=symbol,
            items=shown,
            more=len(items) > len(shown),
            meta=TimelineMeta(
                as_of=now.astimezone(UTC),
                days=_DAYS,
                large_move_pct=_LARGE_MOVE_PCT,
                synthetic=self._provider.synthetic or any(item.synthetic for item in shown),
                issues=[*said_of_filings, *said_of_news, *said_of_prices],
            ),
        )
        counts = ", ".join(
            f"{sum(item.kind == kind for item in shown)} {words}"
            for kind, words in (
                ("announcement", "from the company"),
                ("news", "linked headlines"),
                ("price_move", "large price moves"),
            )
        )
        return ToolResult(
            summary=" ".join(
                [
                    f"The newest {len(shown)} events of {symbol} in {_DAYS} days: {counts}.",
                    *found.meta.issues,
                ]
            ),
            data=found.model_dump(mode="json"),
            source=self.title,
            as_of=found.meta.as_of.isoformat(),
            synthetic=found.meta.synthetic,
            untrusted_text=[
                text
                for item in shown
                if item.kind != "price_move"
                for text in (item.title, item.detail, item.source, item.url)
                if text
            ],
        )

    def _announced(self, ticker: str) -> tuple[list[TimelineItem], list[str]]:
        try:
            found = self._announcements.read(ticker)
        except ToolError as error:
            return [], [str(error)]
        if found.synthetic and not self._provider.synthetic:
            return [], ["No company announcements are loaded yet."]
        return [
            TimelineItem(
                id=f"announcement:{_digest(ticker, item.date.isoformat(), item.subject)}",
                kind="announcement",
                date=item.date,
                time=None,
                title=item.subject,
                detail=item.category or None,
                source=found.source,
                url=item.attachment,
                synthetic=found.synthetic,
            )
            for item in found.items
        ], found.issues

    async def _news(
        self, ticker: str, limit: int, now: datetime
    ) -> tuple[list[TimelineItem], list[str]]:
        reading = await self._worldmonitor.events()
        if reading.value:  # the worker does this too: here it keeps an app without one current
            await self._events.save(reading.value.events)
        wanted = Wanted(symbols=[ticker])
        found, synthetic = await self._events.find(wanted, limit), False
        issues = [] if reading.health is Health.OK else [reading.detail]
        # As on the news page: made-up news never stands beside real news or real prices.
        if (
            reading.health is Health.NOT_CONFIGURED
            and self._provider.synthetic
            and not found
            and not await self._events.has_any()
        ):
            _, found = await self._events.sample(wanted, limit)
            synthetic = True
            issues.append("The headlines are made up.")
        return [_headline(event, now, synthetic) for event in found], issues

    def _moves(self, symbol: str, since: datetime) -> tuple[list[TimelineItem], list[str]]:
        try:
            self._provider.last_session()  # says so when no price at all is loaded
            bars, meta = self._provider.bars(symbol, start=since.date() - _BEFORE)
        except UnknownSymbol:
            raise
        except ToolError as error:
            return [], [str(error)]

        def move(day: Any, time: datetime | None, change: float, title: str) -> TimelineItem:
            return TimelineItem(
                id=f"price_move:{symbol}:{day}",
                kind="price_move",
                date=day,
                time=time,
                title=title.format(f"{abs(change):.1f}% {'higher' if change > 0 else 'lower'}"),
                detail=None,
                source=meta.source,
                url=None,
                synthetic=meta.synthetic,
            )

        moves = []
        for before, bar in pairwise(bars):
            change = (bar.close / before.close - 1) * 100
            if abs(change) >= _LARGE_MOVE_PCT:
                # It names the day, because a stock may not have traded for a while.
                title = f"Closed {{}} than on {before.date:%d %b %Y}"
                moves.append(move(bar.date, None, change, title))
        # Today, before there is a close. From tomorrow the close takes its place, by the same id.
        quotes = self._live.batch(self._live.named(symbol))["quotes"] if self._live else []
        for quote in quotes:
            day = quote["time"].astimezone(IST).date()
            change = (quote["last"] / quote["prev_close"] - 1) * 100
            if (
                day > bars[-1].date
                and quote["quality"] is not Quality.SUSPECT
                and abs(change) >= _LARGE_MOVE_PCT
            ):
                title = "Last traded {} than the close before"
                moves.append(move(day, quote["time"], change, title))
        # Such as that no splits are loaded, which would make one look like a fall.
        return moves, self._provider.meta().issues if moves else []


def _headline(event: dict[str, Any], now: datetime, synthetic: bool) -> TimelineItem:
    seen = _utc(event["available_at"]) or now
    at = min(_utc(event["occurred_at"]) or seen, seen)  # a source can give a day still to come
    strongest = event["impacts"][0]  # the event is here because it has one
    return TimelineItem(
        id=f"news:{event['id']}",
        kind="news",
        date=at.astimezone(IST).date(),
        time=at,
        title=event["title"],
        detail=f"{_COULD[strongest['direction']]}. {strongest['reason']}",
        source=event["source"],
        url=event["url"],
        synthetic=synthetic,
    )


def _utc(value: datetime | str | None) -> datetime | None:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return None if value is None else value.astimezone(UTC)


def _digest(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]
