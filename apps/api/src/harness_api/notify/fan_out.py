"""Turns what happened into notifications and webhook deliveries, once each.

An account saves its events in the table ``outbox``, in the transaction that saves the account. Each
row is read here once: what it leads to, and ``told_at``, which says that it was read, are one
transaction. It needs no Redis, and never holds up an order.

Alerts fire in a file for each organisation (``alerts``). ``NotificationMarkRow`` has the number of
the last one that was read there.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

import structlog
from harness_monitoring.notify.inapp import InAppChannel, InboxItem
from harness_monitoring.service import MonitoringService
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from harness_api.context import Caller, acting_as
from harness_api.core.envelopes import to_envelope
from harness_api.db import NEWS, NotificationMarkRow, OutboxRow, Sessions, listening
from harness_api.notify.feed import Feed
from harness_api.notify.texts import Kind, Notice, notice_of
from harness_api.notify.webhooks import EVENTS, Outgoing, Webhooks
from harness_api.tenancy import across, current_organisation

log = structlog.get_logger("harness_api.fan_out")

_BATCH = 200
_POLL_SECONDS = 2.0
_PAUSE_SECONDS = 60.0
_PRUNE_SECONDS = 3600.0
_FIRST_LOOK = 20
"""How many alerts are told when those of an organisation are read first. The rest is history."""
_KINDS: dict[str, Kind] = {"alert": "alert", "thesis": "forecast"}
_ALERT = "alert.raised.v1"


class FanOut:
    def __init__(
        self,
        sessions: Sessions,
        feed: Feed,
        webhooks: Webhooks,
        alerts: Callable[[], Iterable[tuple[str, MonitoringService]]],
        organisations: Callable[[], Awaitable[Iterable[str]]],
        *,
        sample: bool,
        poll_seconds: float = _POLL_SECONDS,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._feed = feed
        self._webhooks = webhooks
        self._alerts = alerts
        self._organisations = organisations
        self._sample = sample
        self._poll = poll_seconds
        self._clock = clock
        self._news = asyncio.Event()
        self._one = asyncio.Lock()
        self._later: dict[str, float] = {}
        self._pruned_at: float | None = None

    def wake(self) -> None:
        """Call after a commit, so the event doesn't wait for the next look."""
        self._news.set()

    async def run(self, engine: AsyncEngine) -> None:
        """PostgreSQL also tells of rows that other processes saved."""
        while True:
            try:
                async with listening(engine, NEWS, self.wake):
                    while True:
                        self._news.clear()
                        full = await self.look() >= _BATCH
                        await self._prune()
                        if not full:
                            await self._wait()
            except Exception:  # the database may be away; the next round tries again
                log.exception("fan_out_failed")
                await asyncio.sleep(self._poll)

    async def _wait(self) -> None:
        try:
            async with asyncio.timeout(self._poll):
                await self._news.wait()
        except TimeoutError:
            pass

    async def look(self) -> int:
        """Tell what is new. Returns how many account events were read."""
        async with self._one:
            return await self._look()

    async def _look(self) -> int:
        found = await self._waiting()
        for organisation, numbers in found.items():
            await self._for(organisation, lambda n=numbers: self._events(n))  # type: ignore[misc]
        for organisation, service in list(self._alerts()):
            if not self._paused(organisation):
                await self._for(organisation, lambda s=service: self._fired(s.inbox))  # type: ignore[misc]
        return sum(map(len, found.values()))

    async def _for(self, organisation: str, work: Callable[[], Awaitable[None]]) -> None:
        """One organisation's trouble must not cost the others their messages."""
        with acting_as(Caller(organisation_id=organisation)):
            try:
                await work()
            except Exception:
                log.exception("fan_out_of_one_failed", organisation=organisation)
                self._later[organisation] = time.monotonic() + _PAUSE_SECONDS

    def _paused(self, organisation: str) -> bool:
        if self._later.get(organisation, 0.0) > time.monotonic():
            return True
        self._later.pop(organisation, None)
        return False

    async def _waiting(self) -> dict[str, list[int]]:
        paused = [organisation for organisation in list(self._later) if self._paused(organisation)]
        with across("outbox"):
            async with self._sessions() as session:
                rows = await session.execute(
                    select(OutboxRow.organisation_id, OutboxRow.seq)
                    .where(OutboxRow.told_at.is_(None), OutboxRow.organisation_id.not_in(paused))
                    .order_by(OutboxRow.seq)
                    .limit(_BATCH)
                )
                found: defaultdict[str, list[int]] = defaultdict(list)
                for organisation, number in rows:
                    found[organisation].append(number)
        return found

    async def _events(self, numbers: Sequence[int]) -> None:
        async with self._sessions.begin() as session:
            # First, so that of two processes only one goes on with a row.
            taken = await session.scalars(
                update(OutboxRow)
                .where(OutboxRow.seq.in_(numbers), OutboxRow.told_at.is_(None))
                .values(told_at=self._clock())
                .returning(OutboxRow.seq)
                .execution_options(synchronize_session=False)
            )
            rows = await session.scalars(
                select(OutboxRow).where(OutboxRow.seq.in_(taken.all())).order_by(OutboxRow.seq)
            )
            notices: list[Notice] = []
            outgoing: list[Outgoing] = []
            for row in rows:
                try:
                    notice, event = self._read(row)
                except (LookupError, ValueError, TypeError):
                    # It would fail for ever. It stays in domain_events.
                    log.exception("event_unreadable", id=row.event_id, type=row.type)
                    continue
                if notice is not None:
                    notices.append(notice)
                if event.type in EVENTS:
                    outgoing.append(event)
            told = await self._feed.add(session, notices)
            queued = await self._webhooks.queue(session, outgoing)
        self._tell(told, queued)

    def _read(self, row: OutboxRow) -> tuple[Notice | None, Outgoing]:
        event = to_envelope(row.payload, row.organisation_id)
        data = event.payload.model_dump(mode="json")
        # Who pressed the button is in the activity log, and is nobody else's business.
        data.pop("actor", None)
        notice = notice_of(row.payload, event.type, sample=self._sample, at=event.occurred_at)
        return notice, Outgoing(
            row.event_id,
            event.type,
            event.occurred_at,
            data,
            account_id=event.stream_key,
            sequence=event.sequence,
            is_sample=self._sample,
        )

    def _tell(self, told: int, queued: int) -> None:
        """After the commit."""
        if told:
            self._feed.tell(current_organisation())
        if queued:
            self._webhooks.on_queued()

    # --- alerts ---------------------------------------------------------------------------------

    async def _fired(self, inbox: InAppChannel) -> None:
        async with self._sessions() as session:
            mark = await session.scalar(select(NotificationMarkRow.inbox_seq))
        newest = await asyncio.to_thread(lambda: inbox.list(limit=1))
        last = newest[0].seq if newest else 0
        if last == (mark or 0):
            return
        # A lower number: the file was made anew, or brought back from a backup.
        if mark is None or last < mark:
            items = (await asyncio.to_thread(lambda: inbox.list(limit=_FIRST_LOOK)))[::-1]
        else:
            items = await asyncio.to_thread(lambda: inbox.after(mark, limit=_BATCH))
        if items:
            await self._save_fired(mark, items[-1].seq, items)

    async def _save_fired(self, mark: int | None, seen: int, items: Sequence[InboxItem]) -> None:
        row = NotificationMarkRow
        async with self._sessions.begin() as session:
            if mark is None:
                await session.execute(insert(row).values(inbox_seq=seen))
            else:
                moved = await session.scalar(
                    update(row)
                    .where(row.inbox_seq == mark)
                    .values(inbox_seq=seen)
                    .returning(row.inbox_seq)
                    .execution_options(synchronize_session=False)
                )
                if moved is None:  # another process was first
                    return
            told = await self._feed.add(session, [_notice(item) for item in items])
            raised = [_raised(item) for item in items if item.notification.kind == "alert"]
            queued = await self._webhooks.queue(session, raised)
        self._tell(told, queued)

    # --- old rows -------------------------------------------------------------------------------

    async def _prune(self) -> None:
        now = time.monotonic()
        if self._pruned_at is not None and now - self._pruned_at < _PRUNE_SECONDS:
            return
        self._pruned_at = now
        for organisation in await self._organisations():
            with acting_as(Caller(organisation_id=organisation)):
                await self._feed.prune()
                await self._webhooks.prune()


def _notice(item: InboxItem) -> Notice:
    told = item.notification
    return Notice(
        event_id=told.notification_id,
        type=_ALERT if told.kind == "alert" else f"{told.kind}.changed.v1",
        kind=_KINDS.get(told.kind, "system"),
        severity=told.severity,
        title=told.title,
        body=told.body,
        instrument_id=told.instrument_id,
        ref_id=told.ref_id,
        is_sample=told.is_sample,
        at=told.created_at,
    )


def _raised(item: InboxItem) -> Outgoing:
    told = item.notification
    data: dict[str, Any] = {
        "alert_id": told.ref_id or told.notification_id,
        "instrument_id": told.instrument_id,
        "severity": told.severity,
        "title": told.title,
        "body": told.body,
    }
    return Outgoing(told.notification_id, _ALERT, told.created_at, data, is_sample=told.is_sample)
