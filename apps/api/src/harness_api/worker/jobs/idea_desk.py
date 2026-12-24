"""Researches the top leads of each session once and saves a ranked brief, for each organisation.

One job for each session and organisation, ``ideas:2026-12-21:<organisation>``, from the moment the
leads are saved until the next session opens. It queues ordinary research runs and looks again until
they have ended. So every call to the AI model passes the organisation's budget and caps, and a
worker that stops half-way loses nothing. A stock that can't be researched is in the brief with what
the rules said and why there is no more.

Research only reads: nothing here drafts or places an order.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from typing import Any

import structlog
from harness.calendar import SessionCalendar, sample_calendar
from harness.market import MarketDataProvider
from harness.tools import ToolError
from harness_analysis.leads import Lead
from harness_market.session import EXTRA_HOLIDAYS
from harness_research import ResearchService
from harness_research.store_interface import QueueFull
from harness_research.types import RunRecord, RunStatus

from harness_api.context import IDEA_DESK, Caller, acting_as
from harness_api.forecasts import next_open
from harness_api.http import ApiError
from harness_api.ideas import IdeaStore, make_idea, ranked
from harness_api.leads import LeadStore
from harness_api.organisations import Organisations
from harness_api.schemas import IdeaBrief
from harness_api.services import Services
from harness_api.tenancy import current_organisation
from harness_api.worker.queue import NewJob, utc_now
from harness_api.worker.runner import Failed, JobFunction, NotYet, Run

log = structlog.get_logger("harness_api.worker.jobs.idea_desk")

KIND = "ideas"
_LOOK_AGAIN = timedelta(seconds=20)
_MOST = timedelta(hours=2)
"""After that the brief is saved with what there is. People's own runs may be ahead in the queue."""
_TOO_LATE = "Its research was not done in time."


class IdeaDesk:
    def __init__(
        self,
        leads: LeadStore,
        ideas: IdeaStore,
        research: ResearchService,
        provider: MarketDataProvider,
        organisations: Organisations,
        *,
        stocks: int,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        """``stocks`` is how many of the leads are researched. 0 turns the desk off."""
        self._leads = leads
        self._ideas = ideas
        self._research = research
        self._provider = provider
        self._organisations = organisations
        self._stocks = stocks
        self._clock = clock
        self._calendar = (
            sample_calendar() if provider.synthetic else SessionCalendar(EXTRA_HOLIDAYS)
        )

    def functions(self) -> Mapping[str, JobFunction]:
        return {KIND: self._run}

    async def plan(self, now: datetime) -> list[NewJob]:
        """The newest list of leads, until the next session opens."""
        if not self._stocks:
            return []
        saved = await self._leads.read(self._provider.synthetic)
        if saved is None or now >= next_open(self._calendar, saved.list.day):
            return []
        day = saved.list.day
        key = f"{KIND}:{'sample:' if self._provider.synthetic else ''}{day}"
        return [
            NewJob(f"{key}:{one}", KIND, {"day": day.isoformat()}, organisation_id=one)
            for one in await self._organisations.active()
        ]

    async def _run(self, run: Run) -> None:
        day = date.fromisoformat(run.payload["day"])
        synthetic = self._provider.synthetic
        if await self._ideas.read(synthetic, day) is not None:
            await run.save({**run.progress, "status": "there already"})
            return
        saved = await self._leads.read(synthetic, day)
        if saved is None:
            raise Failed(f"No leads are saved for {day}.")
        top = saved.list.leads[: self._stocks]
        started: dict[str, str] = dict(run.progress.get("runs", {}))
        since = datetime.fromisoformat(run.progress.get("since") or self._clock().isoformat())
        progress: dict[str, Any] = {"since": since.isoformat(), "runs": started}
        if full := run.progress.get("full"):
            progress["full"] = full
        over = self._clock() >= min(since + _MOST, next_open(self._calendar, day))

        why_not: dict[str, str] = {}
        waits = False
        for symbol in map(_symbol, top):
            if symbol in started:
                continue
            if over:  # a used-up daily cap says so itself
                why_not[symbol] = str(run.progress.get("full") or _TOO_LATE)
                continue
            try:
                started[symbol] = await self._start(symbol)
            except QueueFull as error:  # someone else's runs, or our own that came before this one
                waits = True
                progress["full"] = str(error)
            except (ToolError, ApiError) as error:  # turned off, or no budget or plan is left
                why_not[symbol] = str(getattr(error, "message", error))
            else:
                await run.save(progress)
        records = {symbol: await self._record(run_id) for symbol, run_id in started.items()}
        unfinished = [r for r in records.values() if r is not None and not r.status.finished]
        if (waits or unfinished) and not over:
            await run.save(progress)
            raise NotYet("The research is not done yet.", _LOOK_AGAIN)
        for record in unfinished:
            await self._research.store.cancel(record.id)
        await self._save(day, top, records, why_not)
        researched = sum(r is not None and r.status is RunStatus.DONE for r in records.values())
        counts = {"stocks": len(top), "researched": researched}
        await run.save({**progress, "status": "saved", **counts})
        log.info("idea_brief_saved", day=day.isoformat(), **counts)

    async def _start(self, symbol: str) -> str:
        """Asking again for one that waits or runs gives the same run."""
        desk = Caller(user_id=IDEA_DESK, organisation_id=current_organisation())
        with acting_as(desk):
            record, _ = await self._research.start(symbol)
        return record.id

    async def _record(self, run_id: str) -> RunRecord | None:
        return await self._research.store.get(run_id)

    async def _save(
        self,
        day: date,
        top: tuple[Lead, ...],
        records: Mapping[str, RunRecord | None],
        why_not: Mapping[str, str],
    ) -> None:
        names = {i.symbol: i.name for i in await asyncio.to_thread(self._provider.instruments)}
        ideas = []
        for lead in top:
            symbol = _symbol(lead)
            record = records.get(symbol)
            report, why = None, why_not.get(symbol)
            if record is None:
                why = why or "Its research is gone."
            elif record.status is RunStatus.DONE:
                report = record.report
            else:
                why = record.error or _TOO_LATE
            ideas.append(make_idea(lead, names.get(symbol, ""), report, why))
        await self._ideas.save(
            IdeaBrief(
                day=day,
                synthetic=self._provider.synthetic,
                made_at=self._clock(),
                analysed=self._research.model is not None
                and any(idea.why_not is None for idea in ideas),
                ideas=ranked(ideas),
            )
        )


def _symbol(lead: Lead) -> str:
    """As the provider spells it."""
    return lead.instrument_id.removeprefix("NSE:")


def idea_desk(services: Services, clock: Callable[[], datetime] = utc_now) -> IdeaDesk:
    return IdeaDesk(
        services.leads,
        services.ideas,
        services.research.service,
        services.provider,
        services.organisations,
        stocks=services.settings.idea_desk_runs,
        clock=clock,
    )
