"""Hands new announcements, new news and the day's loss to the alerts of each organisation.

Announcements come from the files that the worker loads, and news from ``world_events``. Both are
the same for everyone, and each organisation's own file remembers which of them its alerts already
had. So an event is judged once, also after a restart. The loss is that of the organisation's own
paper account.

Made-up announcements are marked as samples, and so is every message that comes from them. Made-up
headlines never get here, because they are never stored.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Protocol

import structlog
from harness.calendar import IST
from harness.paper import DayResult
from harness.tools import ToolError
from harness_market import AnnouncementStore
from harness_market.announcements import Announcement, day_end
from harness_monitoring.alerts.engine import DAY_ONLY_AGE
from harness_monitoring.alerts.rules import DailyLoss
from harness_monitoring.service import MonitoringService
from harness_monitoring.types import AccountDay, MarketEvent
from sqlalchemy import select

from harness_api.alerts import AlertsByOrganisation
from harness_api.context import Caller, acting_as
from harness_api.db import Sessions, WorldEventImpactRow, WorldEventRow
from harness_api.http import ApiError

log = structlog.get_logger("harness_api.alert_events")

_LOOK_SECONDS = 30.0
_NEWS_AGE = timedelta(days=1)
"""How far back stored news is looked at. The alerts themselves drop a story older than 6 hours."""
_ANNOUNCEMENTS = 20_000
"""The newest of all companies: more than ``DAY_ONLY_AGE`` of them, even when results are out."""
_SEVERITY = {"low": 0.2, "medium": 0.5, "high": 0.8}


class Account(Protocol):
    async def day_result(self) -> DayResult: ...


class Accounts(Protocol):
    def ours(self) -> Account:
        """The paper account of the caller's organisation."""
        ...


class AlertEvents:
    def __init__(
        self,
        alerts: AlertsByOrganisation,
        sessions: Sessions,
        *,
        announcements: AnnouncementStore,
        papers: Accounts,
        synthetic: bool,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        every_seconds: float = _LOOK_SECONDS,
    ) -> None:
        """``synthetic`` says that prices are made up, and with them what the account lost."""
        self._alerts = alerts
        self._sessions = sessions
        self._announcements = announcements
        self._papers = papers
        self._synthetic = synthetic
        self._clock = clock
        self._every = every_seconds

    async def run(self) -> None:
        while True:
            try:
                await self.look()
            except Exception:  # the database may be away; the next round tries again
                log.exception("alert_events_failed")
            await asyncio.sleep(self._every)

    async def look(self) -> None:
        services = self._alerts.services()
        try:
            filed = await asyncio.to_thread(self._filed)
        except ToolError as error:  # a file that can't be read now must not cost the rest
            log.warning("alerts_without_announcements", error=str(error))
        else:
            await self._hand_over("announcements", services, list(filed), filed)
        await self._hand_over("news", services, await self._stored())
        for organisation, service in services:
            with acting_as(Caller(organisation_id=organisation)):
                await self._loss(organisation, service)

    async def _hand_over(
        self,
        source: str,
        services: Sequence[tuple[str, MonitoringService]],
        ids: Sequence[str],
        known: Mapping[str, MarketEvent] | None = None,
    ) -> None:
        """Give each service the events that are new to it. Without ``known`` they are read from
        the database, and only when some are new."""
        wanted: dict[str, set[str]] = {}
        for organisation, service in services:
            try:
                wanted[organisation] = await asyncio.to_thread(service.seen.new, source, ids)
            except Exception:  # one broken file must not cost the others their alerts
                log.exception("alert_events_not_read", organisation=organisation, source=source)
        if not any(wanted.values()):
            return
        if known is None:
            known = await self._read(set().union(*wanted.values()))
        for organisation, service in services:
            mine = [event for id_, event in known.items() if id_ in wanted.get(organisation, ())]
            if not mine:
                continue
            try:
                await self._give(service, source, mine)
            except Exception:
                log.exception("alert_events_not_saved", organisation=organisation, source=source)

    async def _give(
        self, service: MonitoringService, source: str, events: Sequence[MarketEvent]
    ) -> None:
        # The clock of sample prices can stand hours away from the real one, by which these are
        # timed. The alerts of the service go by its own.
        off = service.clock.now() - self._clock()
        service.tick()  # sees an alert that was made a moment ago
        done: list[str] = []
        try:
            for event in events:
                # On this thread, as the prices are: the service wants both on one.
                service.on_event(_moved(event, off))
                done.append(event.event_id)
                await asyncio.sleep(0)  # prices go first
        finally:
            await asyncio.to_thread(service.seen.handled, source, done)

    def _filed(self) -> dict[str, MarketEvent]:
        """Announcements by id, oldest first. An id is made of all that the company said."""
        found = self._announcements.newest(limit=_ANNOUNCEMENTS)
        if found.synthetic and not self._synthetic:
            return {}
        first = (self._clock() - DAY_ONLY_AGE).astimezone(IST).date()
        if found.synthetic and found.items:
            # The samples move on with the calendar, so each day all of them would look new.
            first = found.items[0].date
        recent = [item for item in reversed(found.items) if item.date >= first]
        return {
            event.event_id: event
            for event in (_filing(i, found.source, found.as_of, found.synthetic) for i in recent)
        }

    async def _stored(self) -> list[str]:
        """Ids of the news that came lately and is linked to its stocks."""
        row = WorldEventRow
        async with self._sessions() as session:
            found = await session.scalars(
                select(row.id)
                .where(row.linked_at.is_not(None), row.available_at >= self._clock() - _NEWS_AGE)
                .order_by(row.available_at, row.id)
            )
            return list(found)

    async def _read(self, ids: set[str]) -> dict[str, MarketEvent]:
        row, link = WorldEventRow, WorldEventImpactRow
        async with self._sessions() as session:
            events = list(
                await session.scalars(
                    select(row).where(row.id.in_(ids)).order_by(row.available_at, row.id)
                )
            )
            links = await session.execute(
                select(link.event_id, link.symbol, link.reason)
                .where(link.event_id.in_(ids))
                .order_by(link.symbol, link.rule_id)
            )
            reasons: defaultdict[str, dict[str, str]] = defaultdict(dict)
            for event_id, symbol, reason in links:
                reasons[event_id].setdefault(f"NSE:{symbol}", reason)
        return {event.id: _story(event, reasons[event.id]) for event in events}

    async def _loss(self, organisation: str, service: MonitoringService) -> None:
        """Nothing is read for an organisation without an alert on it."""
        try:
            active = await asyncio.to_thread(service.alerts.list, status="active", limit=None)
            if not any(isinstance(rule.spec.trigger, DailyLoss) for rule in active):
                return
            result = await self._papers.ours().day_result()
            service.tick()
            service.on_account(
                AccountDay(
                    session=result.session,
                    loss=result.loss,
                    max_daily_loss=result.limit,
                    as_of=service.clock.now(),
                    is_sample=self._synthetic,
                )
            )
        except (ApiError, ToolError) as error:  # no prices yet, or the books are being checked
            log.info("daily_loss_unknown", organisation=organisation, reason=str(error))
        except Exception:
            log.exception("daily_loss_not_checked", organisation=organisation)


def _filing(item: Announcement, source: str, loaded_at: datetime, is_sample: bool) -> MarketEvent:
    said = f"{item.category}: {item.subject}" if item.category else item.subject
    return MarketEvent(
        event_id=hashlib.sha256(item.model_dump_json().encode()).hexdigest()[:32],
        kind="announcement",
        headline=f"{item.symbol}: {said}",
        source=source,
        occurred_at=min(day_end(item.date), loaded_at),
        # When the file was last written, so an alert made after that doesn't fire on it.
        received_at=loaded_at,
        instruments=(f"NSE:{item.symbol}",),
        tags=frozenset({item.category} - {""}),
        verified=True,  # the company itself told the exchange
        is_sample=is_sample,
        day_only=True,
    )


def _story(row: WorldEventRow, reasons: Mapping[str, str]) -> MarketEvent:
    return MarketEvent(
        event_id=row.id,
        kind="news",
        headline=row.title,
        source=row.source,
        occurred_at=row.listed_at,
        received_at=row.available_at,
        instruments=tuple(reasons),
        tags=frozenset({row.category}),
        severity=_SEVERITY.get(row.severity, 0.0),
        reasons=reasons,
    )


def _moved(event: MarketEvent, by: timedelta) -> MarketEvent:
    if abs(by) < timedelta(seconds=1):  # one clock, read twice
        return event
    return replace(event, occurred_at=event.occurred_at + by, received_at=event.received_at + by)
