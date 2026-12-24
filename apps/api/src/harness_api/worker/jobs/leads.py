"""Saves the leads of each session in the evening, before the next one opens.

One job for each session, ``leads:2026-12-21``: from 18:30 IST, every 15 minutes until the prices of
that session are there. A list made after the next open would know part of its result, so it is
never saved: the job fails, which raises the alert JobsFailing. By hand:
``python -m harness_api.worker.leads 2026-12-21``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime, time, timedelta
from typing import Any

import structlog
from harness.calendar import IST, SessionCalendar, close_of
from harness.market import MarketDataProvider, Panel
from harness.tools import ToolError
from harness_analysis.leads import LeadDay, PickLeads
from harness_analysis.leads.rules import pick
from harness_market import Announcement, AnnouncementStore
from harness_market.session import EXTRA_HOLIDAYS

from harness_api.forecasts import next_open
from harness_api.leads import LeadStore
from harness_api.services import Services
from harness_api.worker.queue import NewJob, utc_now
from harness_api.worker.runner import Failed, JobFunction, NotYet, Run, in_thread

log = structlog.get_logger("harness_api.worker.jobs.leads")

KIND = "leads"
_START = time(18, 30)
"""The day's file is there from about 18:00."""
_LOOK_AGAIN = timedelta(minutes=15)
_ANNOUNCED_BY = time(21, 0)
"""IST. From then on the list is made without announcements, so that it can still be read."""
_HISTORY = timedelta(days=400)
"""More than a year of sessions, for the longest look back of a rule."""
_ANNOUNCEMENTS = 20_000
"""The newest of all companies: weeks of them, even when results are out."""


class DailyLeads:
    def __init__(
        self,
        store: LeadStore,
        provider: MarketDataProvider,
        announcements: AnnouncementStore,
        *,
        wait: bool = False,
        rule: PickLeads = pick,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        """``wait`` says that the worker loads the day's announcements too."""
        self._store = store
        self._provider = provider
        self._announcements = announcements
        self._wait = wait
        self._rule = rule
        self._clock = clock
        self._calendar = SessionCalendar(EXTRA_HOLIDAYS, assume_weekdays=provider.synthetic)

    def functions(self) -> Mapping[str, JobFunction]:
        return {KIND: self._run}

    def plan(self, now: datetime) -> list[NewJob]:
        """The last session, until the next one opens."""
        day = self._calendar.last_completed_session(now)
        if now >= next_open(self._calendar, day):
            return []
        key, start = f"{KIND}:{day}", datetime.combine(day, _START, IST)
        if self._provider.synthetic:  # no file to wait for, and no key that a real list needs
            key, start = f"{KIND}:sample:{day}", close_of(day)
        return [NewJob(key, KIND, {"day": day.isoformat()}, start)]

    async def make(self, day: date, *, wait: bool = False) -> dict[str, Any]:
        """Scan every stock and save the list. Returns what was done.

        Raises ``NotYet`` while something is missing and ``Failed`` when it is too late.
        """
        if not self._calendar.is_session(day):
            raise Failed(f"{day} is not a trading day.")
        if await self._store.read(self._provider.synthetic, day) is not None:
            return {"status": "there already"}
        self._still_in_time(day)
        panel = await in_thread(self._prices, day)
        if panel is None:
            raise NotYet(f"The prices of {day} are not there yet.", _LOOK_AGAIN)
        announced = await in_thread(self._announced, day)
        issues: tuple[str, ...] = ()
        if not self._provider.synthetic and not any(item.date == day for item in announced):
            if wait and self._clock() < datetime.combine(day, _ANNOUNCED_BY, IST):
                raise NotYet(f"The announcements of {day} are not there yet.", _LOOK_AGAIN)
            issues = (f"The company announcements of {day} were not loaded.",)
        picks = await in_thread(self._rule, panel, day, announced)
        self._still_in_time(day)
        found = LeadDay(
            day=day,
            synthetic=self._provider.synthetic,
            leads=picks.leads,
            issues=picks.issues + issues,
        )
        if not await self._store.save(found):
            return {"status": "there already"}
        log.info("leads_saved", day=day.isoformat(), leads=len(found.leads))
        return {"status": "saved", "leads": len(found.leads)}

    async def _run(self, run: Run) -> None:
        await run.save(await self.make(date.fromisoformat(run.payload["day"]), wait=self._wait))

    def _still_in_time(self, day: date) -> None:
        if self._clock() >= next_open(self._calendar, day):
            raise Failed(
                f"The session after {day} has opened, so its list can't be saved any more."
            )

    def _prices(self, day: date) -> Panel | None:
        """Every stock's prices up to ``day``, or None while those of ``day`` are not there."""
        try:
            if self._provider.last_session() < day:
                return None
            stocks = [found.symbol for found in self._provider.instruments()]
            panel = self._provider.panel(stocks, day - _HISTORY, day)
        except ToolError:  # nothing is loaded at all
            return None
        dates = panel["close"].index
        return panel if len(dates) and dates[-1].date() == day else None

    def _announced(self, day: date) -> list[Announcement]:
        """What companies had said by the end of ``day``. Made-up news never meets real prices."""
        try:
            found = self._announcements.newest(limit=_ANNOUNCEMENTS)
        except ToolError as error:  # the list is worth more without them than not at all
            log.warning("leads_without_announcements", day=day.isoformat(), error=str(error))
            return []
        if found.synthetic != self._provider.synthetic:
            return []
        return [item for item in found.items if item.date <= day]


def daily_leads(services: Services, clock: Callable[[], datetime] = utc_now) -> DailyLeads:
    return DailyLeads(
        services.leads,
        services.provider,
        services.announcements,
        wait=services.settings.announcements_sync,
        clock=clock,
    )
