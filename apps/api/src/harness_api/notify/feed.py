"""Each person's own notifications: kept, read page by page, counted and followed live.

One row for each person, so that reading one says nothing about anybody else. The rows of an
organisation are added one writer at a time, so ``seq`` only grows for whoever follows them, and the
last one a browser saw is all it needs to go on after a break.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncGenerator, Callable, Collection, Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import orjson
from sqlalchemy import ColumnElement, delete, func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.context import FIRST_ORGANISATION, OWNER, Role, caller
from harness_api.db import NotificationRow, Sessions, UserRow
from harness_api.notify.texts import Notice
from harness_api.tenancy import current_organisation

KEEP = timedelta(days=90)
PAGE = 50
_BATCH = 100
_LOCK = 7_203_116
_QUIET_SECONDS = 15.0
"""How long a stream says nothing. Also how late it hears of what another process did."""


class Feed:
    """All of it is about the caller, except ``add`` and ``prune``."""

    def __init__(
        self,
        sessions: Sessions,
        *,
        quiet: float = _QUIET_SECONDS,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._quiet = quiet
        self._clock = clock
        self._following: defaultdict[str, set[asyncio.Event]] = defaultdict(set)

    # --- the caller's own -----------------------------------------------------------------------

    async def page(
        self, *, before: int | None = None, limit: int = PAGE, unread: bool = False
    ) -> dict[str, Any]:
        """Newest first. ``next`` is the ``before`` of the page after this one."""
        query = select(NotificationRow).where(_mine())
        if before is not None:
            query = query.where(NotificationRow.seq < before)
        if unread:
            query = query.where(NotificationRow.read_at.is_(None))
        async with self._sessions() as session:
            rows = (
                await session.scalars(query.order_by(NotificationRow.seq.desc()).limit(limit + 1))
            ).all()
            count = await _unread(session)
        shown = rows[:limit]
        return {
            "notifications": [view(row) for row in shown],
            "unread": count,
            "next": shown[-1].seq if len(rows) > limit else None,
        }

    async def read(self, ids: Collection[str] = (), up_to: int | None = None) -> int:
        """Mark these, or all up to a ``seq``, as read. Returns how many are unread after it."""
        which = NotificationRow.id.in_(ids) if up_to is None else NotificationRow.seq <= up_to
        async with self._sessions.begin() as session:
            await session.execute(
                update(NotificationRow)
                .where(_mine(), NotificationRow.read_at.is_(None), which)
                .values(read_at=self._clock())
                .execution_options(synchronize_session=False)
            )
            left = await _unread(session)
        self.tell(current_organisation())  # the person's other screens
        return left

    async def follow(self, after: int | None) -> AsyncGenerator[bytes]:
        """Server-sent events without an end: ``notification`` for each new one, with its ``seq``
        as the id, and ``unread`` when that number changes. Without ``after`` it begins now."""
        organisation = current_organisation()
        news = asyncio.Event()
        self._following[organisation].add(news)
        try:
            told: int | None = None
            while True:
                news.clear()
                async with self._sessions() as session:
                    if after is None:
                        after = await session.scalar(
                            select(func.coalesce(func.max(NotificationRow.seq), 0)).where(_mine())
                        )
                    rows = (
                        await session.scalars(
                            select(NotificationRow)
                            .where(_mine(), NotificationRow.seq > after)
                            .order_by(NotificationRow.seq)
                            .limit(_BATCH)
                        )
                    ).all()
                    unread = await _unread(session)
                for row in rows:
                    after = row.seq
                    yield _event("notification", view(row), row.seq)
                if unread != told:
                    told = unread
                    yield _event("unread", {"unread": unread})
                if len(rows) == _BATCH:
                    continue
                try:
                    async with asyncio.timeout(self._quiet):
                        await news.wait()
                except TimeoutError:
                    yield b": quiet\n\n"
        finally:
            self._following[organisation].discard(news)
            if not self._following[organisation]:
                del self._following[organisation]

    # --- for the app ----------------------------------------------------------------------------

    async def add(
        self, session: AsyncSession, notices: Sequence[Notice], *, admins_only: bool = False
    ) -> int:
        """In the caller's transaction, for everyone of the caller's organisation. A notice that is
        there already is left out. Call ``tell`` after the commit. Returns how many were new."""
        if not notices:
            return 0
        organisation = current_organisation()
        if session.get_bind().dialect.name == "postgresql":
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:key, hashtext(:organisation))"),
                {"key": _LOCK, "organisation": organisation},
            )
        known = set(
            await session.scalars(
                select(NotificationRow.event_id)
                .where(NotificationRow.event_id.in_([notice.event_id for notice in notices]))
                .distinct()
            )
        )
        fresh = [notice for notice in notices if notice.event_id not in known]
        users = select(UserRow.id).where(UserRow.disabled_at.is_(None))
        if admins_only:
            users = users.where(UserRow.role == Role.ADMIN)
        people = list(await session.scalars(users))
        if organisation == FIRST_ORGANISATION:  # whoever signs in with the password of the settings
            people.append(OWNER)
        if fresh and people:
            await session.execute(
                insert(NotificationRow),
                [
                    _row(notice, person) | {"created_at": self._clock()}
                    for notice in fresh
                    for person in people
                ],
            )
        return len(fresh)

    def tell(self, organisation: str) -> None:
        for news in self._following.get(organisation, ()):
            news.set()

    async def prune(self) -> None:
        """Of the caller's organisation."""
        async with self._sessions.begin() as session:
            await session.execute(
                delete(NotificationRow).where(NotificationRow.created_at < self._clock() - KEEP)
            )


def _mine() -> ColumnElement[bool]:
    return NotificationRow.owner_id == caller().owner


async def _unread(session: AsyncSession) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(NotificationRow)
        .where(_mine(), NotificationRow.read_at.is_(None))
    )
    return count or 0


def _row(notice: Notice, owner: str) -> dict[str, Any]:
    return {
        "id": uuid4().hex,
        "owner_id": owner,
        "event_id": notice.event_id,
        "type": notice.type,
        "kind": notice.kind,
        "severity": notice.severity,
        "title": notice.title,
        "body": notice.body,
        "instrument_id": notice.instrument_id,
        "ref_id": notice.ref_id,
        "is_sample": notice.is_sample,
        "at": notice.at,
    }


_SHOWN: Iterable[str] = (
    *("id", "seq", "type", "kind", "severity", "title", "body"),
    *("instrument_id", "ref_id", "is_sample", "at", "read_at"),
)


def view(row: NotificationRow) -> dict[str, Any]:
    return {name: getattr(row, name) for name in _SHOWN}


def _event(name: str, data: dict[str, Any], number: int | None = None) -> bytes:
    head = b"" if number is None else b"id: %d\n" % number
    return head + b"event: " + name.encode() + b"\ndata: " + orjson.dumps(data) + b"\n\n"
