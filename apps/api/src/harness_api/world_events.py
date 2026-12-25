"""News and world events, each stored once with the stocks it bears on.

An event stays as it was when this app first had it, so that a later look back sees only what was
known then. Titles, sources and links are untrusted text: they are stored and shown, never obeyed.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from harness.calendar import IST
from harness.market import Instrument, MarketDataProvider
from harness.tools import ToolError
from harness_research.india import NSE_LARGE_CAPS
from harness_research.mapping import load_exposures, map_events
from harness_research.news import NewsFeed, NewsItem, SampleNews
from sqlalchemy import ColumnElement, case, func, select, update
from sqlalchemy.dialects import postgresql, sqlite

from harness_api.db import Sessions, WorldEventImpactRow, WorldEventRow
from harness_api.worldmonitor.normalise import Event

log = structlog.get_logger("harness_api.world_events")

# Rate news bears on every stock of the exchange. A page needs the strongest few.
_IMPACTS_SHOWN = 8
_LINKED_AT_ONCE = 200
_STRENGTHS = ("high", "medium", "low")
_DIRECTIONS = {1: "up", 0: "unclear", -1: "down"}


@dataclass(frozen=True, slots=True)
class Wanted:
    """Which events to list. A None leaves that filter out."""

    symbols: Sequence[str] | None = None
    sector: str | None = None
    category: str | None = None
    severity: str | None = None
    country: str | None = None


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EventStore:
    def __init__(
        self,
        sessions: Sessions,
        provider: MarketDataProvider,
        *,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._sessions = sessions
        self._provider = provider
        self._clock = clock
        self._linking = asyncio.Lock()

    async def save(self, events: Sequence[Event]) -> int:
        """Store the events that are new, and link them to stocks. Returns how many were new.

        Safe to repeat, and safe while another process does the same.
        """
        new = await self._add(events)
        await self._link()
        return new

    async def _add(self, events: Sequence[Event]) -> int:
        ids = [event.id for event in events]
        async with self._sessions() as session:
            known = set(
                await session.scalars(select(WorldEventRow.id).where(WorldEventRow.id.in_(ids)))
            )
        now = self._clock()
        rows = {event.id: _row(event, now) for event in events if event.id not in known}
        if not rows:
            return 0
        async with self._sessions.begin() as session:
            on_postgres = session.get_bind().dialect.name == "postgresql"
            insert = postgresql.insert if on_postgres else sqlite.insert
            added = await session.scalars(
                insert(WorldEventRow)
                .values(list(rows.values()))
                .on_conflict_do_nothing()
                .returning(WorldEventRow.id)
            )
            return len(added.all())

    async def _link(self) -> None:
        """Link the events that have no links yet, also those that an earlier run left behind."""
        async with self._linking:
            async with self._sessions() as session:
                waiting = list(
                    await session.scalars(
                        select(WorldEventRow)
                        .where(WorldEventRow.linked_at.is_(None))
                        .order_by(WorldEventRow.available_at.desc(), WorldEventRow.id)
                        .limit(_LINKED_AT_ONCE)
                    )
                )
            if not waiting:
                return
            items = [
                NewsItem(id=row.id, title=row.title, country=row.country, source=row.source)
                for row in waiting
            ]
            try:
                links = await asyncio.to_thread(self._impacts, items)
            except ToolError as error:  # no prices loaded, so no stocks are known yet
                log.warning("world_events_not_linked", reason=str(error), count=len(items))
                return
            for item in items:
                await self._save_links(item.id, links.get(item.id, []))

    def _impacts(self, items: Sequence[NewsItem]) -> dict[str, list[dict[str, Any]]]:
        stocks = self._provider.instruments()
        if not stocks:
            raise ToolError("The market data has no stocks yet.")
        sectors = {stock.symbol: _sector(stock) for stock in stocks}
        sources = {row.id: row.source for row in load_exposures()}
        found: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
        for impact in map_events(items, stocks):
            reason = ": ".join(impact.path[:-1])  # the last part is the stock itself
            found[impact.event_id].append(
                {
                    "event_id": impact.event_id,
                    "symbol": impact.instrument_id,
                    "rule_id": impact.rule_id,
                    "sector": sectors[impact.instrument_id],
                    "direction": _DIRECTIONS[impact.direction],
                    "strength": impact.strength,
                    "reason": reason[:1].upper() + reason[1:],
                    "source_url": sources.get(impact.rule_id),
                }
            )
        return found

    async def _save_links(self, event_id: str, links: list[dict[str, Any]]) -> None:
        async with self._sessions.begin() as session:
            if links:
                connection = await session.connection()
                on_postgres = connection.dialect.name == "postgresql"
                insert = postgresql.insert if on_postgres else sqlite.insert
                await connection.execute(
                    insert(WorldEventImpactRow.__table__).on_conflict_do_nothing(),  # type: ignore[arg-type]  # a mapped class always has a Table
                    links,
                )
            await session.execute(
                update(WorldEventRow)
                .where(WorldEventRow.id == event_id)
                .values(linked_at=self._clock())
            )

    async def sample(self, wanted: Wanted, limit: int) -> tuple[NewsFeed, list[dict[str, Any]]]:
        """Made-up events in the shape of ``find``, for an app without a news service.

        They are never stored, so that they can't pass for real ones later.
        """
        feed = await SampleNews(self._clock().astimezone(IST).date()).latest()
        try:
            links = await asyncio.to_thread(self._impacts, feed.items)
        except ToolError:
            links = {}
        found = []
        for item in feed.items:
            fits = [
                link
                for link in links.get(item.id, [])
                if (wanted.symbols is None or link["symbol"] in wanted.symbols)
                and (wanted.sector is None or link["sector"] == wanted.sector)
            ]
            if (
                (not fits and (wanted.symbols is not None or wanted.sector is not None))
                or (wanted.category is not None and item.category != wanted.category)
                or (wanted.severity is not None and item.severity != wanted.severity)
                or (wanted.country is not None and item.country != wanted.country)
            ):
                continue
            fits.sort(
                key=lambda link: (
                    _STRENGTHS.index(link["strength"]),
                    link["symbol"],
                    link["rule_id"],
                )
            )
            found.append(
                {
                    **item.model_dump(),
                    "available_at": item.occurred_at,
                    "impacts": fits[:_IMPACTS_SHOWN],
                    "linked_stocks": len({link["symbol"] for link in fits}),
                }
            )
        return feed, found[:limit]

    async def has_any(self) -> bool:
        async with self._sessions() as session:
            return await session.scalar(select(WorldEventRow.id).limit(1)) is not None

    async def find(self, wanted: Wanted, limit: int) -> list[dict[str, Any]]:
        """Events, newest first, with the stocks that fit ``wanted``."""
        stocks: list[ColumnElement[bool]] = []
        if wanted.symbols is not None:
            stocks.append(WorldEventImpactRow.symbol.in_(wanted.symbols))
        if wanted.sector is not None:
            stocks.append(WorldEventImpactRow.sector == wanted.sector)
        query = select(WorldEventRow)
        if wanted.category is not None:
            query = query.where(WorldEventRow.category == wanted.category)
        if wanted.severity is not None:
            query = query.where(WorldEventRow.severity == wanted.severity)
        if wanted.country is not None:
            query = query.where(WorldEventRow.country == wanted.country)
        if stocks:
            query = query.where(
                WorldEventRow.id.in_(select(WorldEventImpactRow.event_id).where(*stocks))
            )
        query = query.order_by(WorldEventRow.listed_at.desc(), WorldEventRow.id).limit(limit)

        async with self._sessions() as session:
            events = list(await session.scalars(query))
            fits = [WorldEventImpactRow.event_id.in_([event.id for event in events]), *stocks]
            strength = case({"high": 0, "medium": 1}, value=WorldEventImpactRow.strength, else_=2)
            place = func.row_number().over(
                partition_by=WorldEventImpactRow.event_id,
                order_by=(strength, WorldEventImpactRow.symbol, WorldEventImpactRow.rule_id),
            )
            numbered = select(WorldEventImpactRow, place.label("place")).where(*fits).subquery()
            shown = await session.execute(
                select(numbered)
                .where(numbered.c.place <= _IMPACTS_SHOWN)
                .order_by(numbered.c.event_id, numbered.c.place)
            )
            impacts: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
            for row in shown.mappings():
                impacts[row["event_id"]].append(
                    {
                        name: row[name]
                        for name in (
                            "symbol",
                            "direction",
                            "strength",
                            "reason",
                            "rule_id",
                            "source_url",
                        )
                    }
                )
            counts = await session.execute(
                select(
                    WorldEventImpactRow.event_id,
                    func.count(WorldEventImpactRow.symbol.distinct()),
                )
                .where(*fits)
                .group_by(WorldEventImpactRow.event_id)
            )
            linked = {row[0]: row[1] for row in counts}
        return [
            {
                "id": event.id,
                "title": event.title,
                "category": event.category,
                "severity": event.severity,
                "country": event.country,
                "source": event.source,
                "url": event.url,
                "occurred_at": event.occurred_at,
                "available_at": event.available_at,
                "impacts": impacts[event.id],
                "linked_stocks": linked.get(event.id, 0),
            }
            for event in events
        ]


def _row(event: Event, now: datetime) -> dict[str, Any]:
    occurred = None if event.occurred_at is None else datetime.fromisoformat(event.occurred_at)
    return {
        **event.model_dump(),
        "occurred_at": occurred,
        "available_at": now,
        # A date in the future would keep a story at the top until that day comes.
        "listed_at": now if occurred is None else min(occurred, now),
    }


def _sector(stock: Instrument) -> str:
    """As the matching sees it: price files without sectors get the one we know."""
    return stock.sector.strip() or NSE_LARGE_CAPS.get(stock.symbol, ("",))[0]
