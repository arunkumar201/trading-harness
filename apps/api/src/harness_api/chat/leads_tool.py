"""The saved daily leads and how past ones did, as tools. They read what the worker saved, and pick
nothing themselves."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from datetime import date, datetime

from harness.market import MarketDataProvider
from harness.tools import Health, Tool, ToolError, ToolInput, ToolResult
from pydantic import Field

from harness_api import lead_record, schemas
from harness_api.db import is_database_down
from harness_api.http import DATABASE_DOWN
from harness_api.leads import LeadStore, view

SOURCE = "Daily leads"
NOT_ADVICE = "A lead is a stock worth a look. It is not an order or advice."


class LeadsInput(ToolInput):
    day: date | None = Field(
        default=None, description="A session, such as 2026-12-21. Leave it out for the newest list."
    )


class RecordInput(ToolInput):
    limit: int = Field(default=10, ge=1, le=50, description="The most past leads to list.")


class LeadConnector:
    name = "leads"
    title = "Daily leads"

    def __init__(
        self, store: LeadStore, provider: MarketDataProvider, clock: Callable[[], datetime]
    ) -> None:
        self._store = store
        self._provider = provider
        self._clock = clock

    def tools(self) -> Iterable[Tool]:
        return (
            Tool(
                name="get_daily_leads",
                description="The saved list of stocks worth a look after one session, ranked by "
                "fixed rules, each with its reasons, what speaks against it and the price that "
                "would prove it wrong. Use it when the person asks for today's leads or stock "
                "ideas. Always give what speaks against a lead beside the reasons, and never add "
                "a stock. An empty list is a normal answer.",
                input_model=LeadsInput,
                handler=self._leads,
            ),
            Tool(
                name="get_lead_record",
                description="How past daily leads did after charges, against the average stock "
                "over the same days: totals over all of them, and the newest ones. Give it when "
                "the person asks whether the leads are any good, and say so when they are too few "
                "to judge.",
                input_model=RecordInput,
                handler=self._record,
            ),
        )

    async def status(self) -> tuple[Health, str]:
        try:
            saved = await self._store.read(self._provider.synthetic)
        except Exception as error:
            if is_database_down(error):
                return Health.DOWN, DATABASE_DOWN
            raise
        if saved is None:
            return Health.OK, "No list is saved yet. One is saved after each session."
        return Health.OK, f"The newest list is of {saved.list.day}."

    async def _leads(self, asked: LeadsInput) -> ToolResult:
        found = await view(self._store, self._provider, asked.day)
        return ToolResult(
            summary=_said(found, asked.day),
            data=found.model_dump(mode="json"),
            source=SOURCE,
            as_of=found.day.isoformat() if found.day else None,
            synthetic=found.synthetic,
            untrusted_text=[source.title for lead in found.leads for source in lead.sources],
        )

    async def _record(self, asked: RecordInput) -> ToolResult:
        synthetic = self._provider.synthetic
        days = await self._store.all(synthetic)
        try:
            found = await asyncio.to_thread(
                lead_record.record,
                days,
                self._provider,
                now=self._clock(),
                limit=asked.limit,
                offset=0,
            )
            newest = await asyncio.to_thread(self._provider.last_session) if days else None
        except ToolError as error:  # no prices are loaded
            raise ToolError(f"The record can't be worked out now. {error}") from error
        return ToolResult(
            summary=" ".join(
                [f"{found.count or 'No'} leads are saved.", *map(_total, found.totals)]
            ),
            data=found.model_dump(mode="json"),
            source=SOURCE,
            as_of=newest.isoformat() if newest else None,
            synthetic=synthetic,
        )


def _said(found: schemas.LeadsView, asked: date | None) -> str:
    if found.day is None:
        return f"No list of leads is saved{f' for {asked}' if asked else ' yet'}."
    if not found.leads:
        said = f"The rules found nothing worth a look at the close of {found.day}."
    else:
        listed = " ".join(f"{lead.rank}. {lead.symbol}: {lead.reasons[0]}" for lead in found.leads)
        count = len(found.leads)
        many = f"{count} lead{'' if count == 1 else 's'}"
        said = f"{many} from the close of {found.day}. {listed} {NOT_ADVICE}"
    if found.unlisted_day:
        said += f" This is an older list: none is saved for {found.unlisted_day} yet."
    return said


def _total(total: schemas.LeadTotal) -> str:
    after = f"After {total.horizon} sessions"
    if total.mean_return_pct is None or total.mean_average_pct is None:
        return f"{after}: none has finished, so there are too few to judge."
    said = (
        f"{after}: {total.finished} finished, {total.beat_average} did better than the average "
        f"stock, and the mean return was {total.mean_return_pct:+.2f}% against "
        f"{total.mean_average_pct:+.2f}% for the average stock."
    )
    return said if total.enough else f"{said} That is too few to judge."
