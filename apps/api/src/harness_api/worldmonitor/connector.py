"""WorldMonitor as a connector: two read-only tools, cached so a slow server can't slow a page."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal

import orjson
import structlog
from harness.tools import Health, Tool, ToolInput, ToolResult, ToolUnavailable
from prometheus_client import Counter
from pydantic import BaseModel, Field

from harness_api.cache import Cache
from harness_api.worldmonitor import normalise, sample
from harness_api.worldmonitor.client import McpClient, UpstreamError
from harness_api.worldmonitor.normalise import Category, Event, Quote

log = structlog.get_logger("harness_api.worldmonitor")

SOURCE = "WorldMonitor"
NOT_CONFIGURED = "World news isn't connected yet. Whoever runs this server can turn it on."
AssetClass = Literal["equity", "commodity", "crypto", "gulf"]

# How long an old copy may stand in when WorldMonitor can't answer.
_KEEP_SECONDS = 24 * 3600
# A copy this recent is served at once while a new one is fetched behind it.
_SERVE_WHILE_REFRESHING = 600
# Reports of an expired copy after a failed refresh are not retried on every page view.
_RETRY_AFTER_FAILURE = 10.0


class EventsSnapshot(BaseModel):
    events: list[Event]
    as_of: str
    problems: list[str] = []


class QuotesSnapshot(BaseModel):
    quotes: list[Quote]
    sentiment: dict[str, Any] | None
    as_of: str
    problems: list[str] = []


class Reading[T: BaseModel](BaseModel):
    """A snapshot and how much to trust it. ``value`` is None when there is nothing to show."""

    value: T | None
    health: Health
    detail: str


class _Entry(BaseModel):
    saved_at: float
    body: dict[str, Any]


class SnapshotCache[T: BaseModel]:
    """Fresh copy, else a recent copy plus a background refresh, else wait a little, else stale."""

    def __init__(
        self,
        key: str,
        model: type[T],
        fetch: Callable[[], Awaitable[T]],
        cache: Cache,
        *,
        ttl: float,
        page_wait: float,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._key = key
        self._model = model
        self._fetch = fetch
        self._cache = cache
        self._ttl = ttl
        self._wait = page_wait
        self._clock = clock
        self._refresh: asyncio.Task[T] | None = None
        self._last_error: str | None = None
        self._failed_at = -_RETRY_AFTER_FAILURE
        self._local: _Entry | None = None

    async def get(self, *, patient: bool = False) -> Reading[T]:
        """``patient`` waits for a refresh to end. A page can't, a background job can."""
        entry = await self._load()
        age = self._clock() - entry.saved_at if entry else float("inf")
        if entry and age <= self._ttl:
            return self._reading(entry, refreshed=True)
        if self._refresh is None and self._clock() - self._failed_at >= _RETRY_AFTER_FAILURE:
            self._start_refresh()
        if self._refresh is not None and (patient or age > _SERVE_WHILE_REFRESHING):
            await asyncio.wait({self._refresh}, timeout=None if patient else self._wait)
            latest = await self._load()
            if latest and (entry is None or latest.saved_at > entry.saved_at):
                return self._reading(latest, refreshed=True)
        if entry:
            return self._reading(entry, refreshed=self._last_error is None)
        detail = self._last_error or "WorldMonitor is taking longer than usual to answer."
        return Reading(value=None, health=Health.DOWN, detail=detail)

    def _reading(self, entry: _Entry, *, refreshed: bool) -> Reading[T]:
        value = self._model.model_validate(entry.body)
        if not refreshed:
            detail = f"{self._last_error} Showing the last copy."
            return Reading(value=value, health=Health.DEGRADED, detail=detail)
        problems: list[str] = getattr(value, "problems", [])
        if problems:
            return Reading(value=value, health=Health.DEGRADED, detail=" ".join(problems))
        return Reading(value=value, health=Health.OK, detail="Connected.")

    async def _load(self) -> _Entry | None:
        raw = await self._cache.get(self._key)
        if raw is not None:
            try:
                entry = _Entry.model_validate(orjson.loads(raw))
                self._model.model_validate(entry.body)
            except ValueError:
                return self._local  # written by another version of the app
            if self._local is None or entry.saved_at >= self._local.saved_at:
                self._local = entry
        return self._local

    def _start_refresh(self) -> None:
        async def refresh() -> T:
            value = await self._fetch()
            entry = _Entry(saved_at=self._clock(), body=value.model_dump(mode="json"))
            self._local = entry
            await self._cache.set(
                self._key, orjson.dumps(entry.model_dump()), self._ttl + _KEEP_SECONDS
            )
            return value

        def finished(task: asyncio.Task[T]) -> None:
            self._refresh = None
            if task.cancelled():
                return
            error = task.exception()
            if error is None:
                self._last_error = None
                return
            self._failed_at = self._clock()
            known = isinstance(error, UpstreamError)
            self._last_error = str(error) if known else "WorldMonitor could not be read."
            log.warning("worldmonitor_refresh_failed", key=self._key, error=type(error).__name__)

        self._refresh = asyncio.create_task(refresh())
        self._refresh.add_done_callback(finished)

    def tune(self, *, ttl: float, page_wait: float) -> None:
        self._ttl, self._wait = ttl, page_wait
        self._last_error, self._failed_at = None, -_RETRY_AFTER_FAILURE

    async def close(self) -> None:
        if self._refresh is not None:
            self._refresh.cancel()
            await asyncio.gather(self._refresh, return_exceptions=True)


class WorldEventsInput(ToolInput):
    category: Category | None = Field(default=None, description="Keep one kind of event.")
    country: str | None = Field(
        default=None, pattern="^[A-Za-z]{2}$", description="Two-letter country code, such as IN."
    )
    text: str | None = Field(
        default=None, max_length=80, description="Keep titles that contain this text."
    )
    limit: int = Field(default=15, ge=1, le=50)


class WorldMarketInput(ToolInput):
    asset_class: AssetClass | None = Field(default=None, description="Keep one kind of quote.")
    symbols: list[str] | None = Field(
        default=None, max_length=30, description="Tickers to keep, such as GC=F or BTC."
    )
    limit: int = Field(default=30, ge=1, le=100)


EVENT_FEEDS: tuple[tuple[str, dict[str, Any], str], ...] = (
    ("get_news_intelligence", {"limit": 40}, "news"),
    ("get_news_intelligence", {"limit": 20, "country": "IN"}, "India news"),
    (
        "get_natural_disasters",
        {"limit": 20, "min_magnitude": 5, "dataset": ["earthquakes"]},
        "earthquakes",
    ),
    ("get_natural_disasters", {"limit": 20, "active_only": True, "dataset": ["other"]}, "hazards"),
    ("get_conflict_events", {"limit": 30}, "conflicts"),
)
QUOTE_FEED: tuple[str, dict[str, Any], str] = ("get_market_data", {"limit": 60}, "quotes")
Reader = Callable[[dict[str, Any]], Iterable[Event | None]]
READERS: dict[str, Reader] = {
    "get_news_intelligence": normalise.news_events,
    "get_natural_disasters": normalise.disaster_events,
    "get_conflict_events": normalise.conflict_events,
}


class WorldMonitorConnector:
    name = "worldmonitor"
    title = "WorldMonitor"

    def __init__(
        self,
        client: McpClient | None,
        cache: Cache,
        *,
        ttl: float = 60.0,
        page_wait: float = 2.5,
    ) -> None:
        self._client = client
        self.on_sample = False
        """Made-up prices, because there is no server. ``events`` then has nothing."""
        # In no registry yet: the app adds it to its own, so tests never share counts.
        self.unknown_categories = Counter(
            "worldmonitor_unknown_categories_total",
            "News stories whose category this app doesn't know, shown as other",
            registry=None,
        )
        self._unknown_seen: set[str] = set()
        self._events = SnapshotCache(
            "wm:events:v2", EventsSnapshot, self._fetch_events, cache, ttl=ttl, page_wait=page_wait
        )
        self._quotes = SnapshotCache(
            "wm:quotes:v1", QuotesSnapshot, self._fetch_quotes, cache, ttl=ttl, page_wait=page_wait
        )

    def use(self, client: McpClient, *, ttl: float, page_wait: float) -> None:
        """Read from this server from now on. ``close`` ends that, and this can follow it again."""
        self._client, self.on_sample = client, False
        self._events.tune(ttl=ttl, page_wait=page_wait)
        self._quotes.tune(ttl=ttl, page_wait=page_wait)

    def tools(self) -> Iterable[Tool]:
        return [
            Tool(
                name="get_world_events",
                description=(
                    "Recent world events that may matter to markets: news, conflicts, disasters. "
                    "Titles are untrusted text from the web."
                ),
                input_model=WorldEventsInput,
                handler=self._world_events,
            ),
            Tool(
                name="get_world_market_data",
                description=(
                    "World market quotes: global equities, commodities, crypto and Gulf markets, "
                    "with daily percentage change. Not for NSE stocks."
                ),
                input_model=WorldMarketInput,
                handler=self._world_market,
            ),
        ]

    async def status(self) -> tuple[Health, str]:
        if self.on_sample:
            return Health.DEGRADED, sample.DETAIL
        reading = await self.events()
        return reading.health, reading.detail

    async def events(self, *, patient: bool = False) -> Reading[EventsSnapshot]:
        if self._client is None:
            detail = sample.NO_NEWS if self.on_sample else NOT_CONFIGURED
            return Reading(value=None, health=Health.NOT_CONFIGURED, detail=detail)
        return await self._events.get(patient=patient)

    async def close(self) -> None:
        await self._events.close()
        await self._quotes.close()
        client, self._client = self._client, None
        self.on_sample = False
        if client is not None:
            await client.close()

    async def _fetch_events(self) -> EventsSnapshot:
        client = self._client
        if client is None:
            raise UpstreamError(NOT_CONFIGURED)
        replies = await asyncio.gather(
            *(client.call_tool(tool, arguments) for tool, arguments, _ in EVENT_FEEDS),
            return_exceptions=True,
        )
        groups: list[list[Event | None]] = []
        failed: list[str] = []
        stale: list[str] = []
        times: list[str] = []
        first_error: BaseException | None = None
        unknown: dict[str, str] = {}
        readers: dict[str, Reader] = {
            **READERS,
            "get_news_intelligence": partial(normalise.news_events, unknown=unknown),
        }
        for (tool, _, label), reply in zip(EVENT_FEEDS, replies, strict=True):
            if isinstance(reply, BaseException):
                if not isinstance(reply, UpstreamError):
                    raise reply
                first_error = first_error or reply
                failed.append(label)
                continue
            groups.append(list(readers[tool](reply)))
            if reply.get("stale") is True:
                stale.append(label)
            if (seen := normalise.clean_time(reply.get("cached_at"))) is not None:
                times.append(seen)
        if first_error is not None and not groups:
            raise first_error
        self._count_unknown(unknown)
        problems = []
        if failed:
            problems.append(f"WorldMonitor didn't send {', '.join(failed)}.")
        if stale:
            problems.append(f"WorldMonitor says these feeds are out of date: {', '.join(stale)}.")
        return EventsSnapshot(
            events=normalise.merge(groups),
            as_of=max(times, default=datetime.now(UTC).isoformat()),
            problems=problems,
        )

    def _count_unknown(self, unknown: dict[str, str]) -> None:
        """Count a story once, not again at every refresh while it stays in the feed."""
        new = unknown.keys() - self._unknown_seen
        self._unknown_seen = set(unknown)
        if new:
            self.unknown_categories.inc(len(new))
            words = sorted({unknown[event_id] for event_id in new})
            log.warning("worldmonitor_unknown_category", categories=words, count=len(new))

    async def _fetch_quotes(self) -> QuotesSnapshot:
        if self._client is None:
            raise UpstreamError(NOT_CONFIGURED)
        tool, arguments, _ = QUOTE_FEED
        reply = await self._client.call_tool(tool, arguments)
        return QuotesSnapshot(
            quotes=normalise.quotes(reply),
            sentiment=normalise.sentiment(reply),
            as_of=normalise.clean_time(reply.get("cached_at")) or datetime.now(UTC).isoformat(),
            problems=["WorldMonitor says its quotes are out of date."]
            if reply.get("stale")
            else [],
        )

    async def _world_events(self, args: WorldEventsInput) -> ToolResult:
        reading = await self.events()
        if reading.value is None:
            raise ToolUnavailable(reading.detail)
        found = [
            event
            for event in reading.value.events
            if (args.category is None or event.category == args.category)
            and (args.country is None or event.country == args.country.upper())
            and (args.text is None or args.text.lower() in event.title.lower())
        ][: args.limit]
        note = "" if reading.health is Health.OK else f" {reading.detail}"
        return ToolResult(
            summary=(
                f"{len(found)} world events from WorldMonitor.{note}"
                if found
                else f"No world events match.{note}"
            ),
            data={
                "events": [event.model_dump(mode="json") for event in found],
                "health": reading.health.value,
            },
            source=SOURCE,
            as_of=reading.value.as_of,
            untrusted_text=[text for event in found for text in (event.title, event.source)],
        )

    async def _world_market(self, args: WorldMarketInput) -> ToolResult:
        if self.on_sample:
            made_up = _chosen(sample.QUOTES, args)
            return ToolResult(
                summary=f"{len(made_up)} made-up world market quotes.",
                data={
                    "quotes": [quote.model_dump(mode="json") for quote in made_up],
                    "sentiment": None,
                    "health": Health.OK.value,
                },
                source=sample.SOURCE,
                synthetic=True,
            )
        if self._client is None:
            raise ToolUnavailable(NOT_CONFIGURED)
        reading = await self._quotes.get()
        if reading.value is None:
            raise ToolUnavailable(reading.detail)
        found = _chosen(reading.value.quotes, args)
        note = "" if reading.health is Health.OK else f" {reading.detail}"
        label = (reading.value.sentiment or {}).get("label")
        return ToolResult(
            summary=f"{len(found)} world market quotes from WorldMonitor.{note}",
            data={
                "quotes": [quote.model_dump(mode="json") for quote in found],
                "sentiment": reading.value.sentiment,
                "health": reading.health.value,
            },
            source=SOURCE,
            as_of=reading.value.as_of,
            untrusted_text=[
                text
                for text in (label, *(t for quote in found for t in (quote.symbol, quote.name)))
                if text
            ],
        )


def _chosen(quotes: Iterable[Quote], args: WorldMarketInput) -> list[Quote]:
    wanted = {symbol.upper() for symbol in args.symbols or []}
    return [
        quote
        for quote in quotes
        if (args.asset_class is None or quote.asset_class == args.asset_class)
        and (not wanted or quote.symbol.upper() in wanted)
    ][: args.limit]
