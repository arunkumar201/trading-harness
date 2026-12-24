"""The in-app inbox. It needs no setup and no network, so it is always on.

The database holds every item; subscribers only make new items show at once. They live in this
process, so run the dispatcher in the process that serves the browser connections.
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from collections.abc import AsyncIterator, Collection, Iterable, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import datetime

from ..clock import Clock, from_us, to_us
from ..db import NO_LIMIT, Row, Storage, marks
from .base import Notification
from .outbox import notification_from_row
from .subjects import RULE_OF_MESSAGE, Subject, subject_of, without

IN_APP = "in_app"

_SELECT = (
    f"SELECT i.seq, i.delivered_us, i.read_us, n.*, {RULE_OF_MESSAGE}"  # noqa: S608 - our own constant
    " FROM inbox i JOIN notifications n USING (notification_id)"
)
_PAGE = 200


@dataclass(frozen=True, slots=True)
class InboxItem:
    seq: int
    """Grows with every item. A client keeps the last one it saw, to catch up after a break."""
    notification: Notification
    delivered_at: datetime
    read_at: datetime | None
    subject: Subject | None = None
    """What it is about. Not known for one that came through a ``Subscription`` as it was sent."""


class Subscription:
    """An endless async iterator over new inbox items for one client."""

    def __init__(self, inbox: InAppChannel, queue_size: int, after_seq: int | None) -> None:
        self._inbox = inbox
        self._loop = asyncio.get_running_loop()
        self._live: asyncio.Queue[InboxItem] = asyncio.Queue(queue_size)
        self._backlog: deque[InboxItem] = deque()
        self._catching_up = after_seq is not None
        self._last_seq = after_seq or 0
        self.dropped = 0
        """Items lost because the client was too slow. They are still in the inbox."""

    def publish(self, item: InboxItem) -> None:
        """Hand over one item from any thread, without waiting for the client."""
        with suppress(RuntimeError):  # the client's event loop has closed
            self._loop.call_soon_threadsafe(self._offer, item)

    def _offer(self, item: InboxItem) -> None:
        if self._live.full():
            self._live.get_nowait()
            self.dropped += 1
        self._live.put_nowait(item)

    def __aiter__(self) -> Subscription:
        return self

    async def __anext__(self) -> InboxItem:
        if self._catching_up and not self._backlog:
            self._backlog.extend(self._inbox.after(self._last_seq, limit=_PAGE))
            self._catching_up = bool(self._backlog)
        if self._backlog:
            item = self._backlog.popleft()
        else:
            item = await self._live.get()
            while item.seq <= self._last_seq:  # already sent from the backlog
                item = await self._live.get()
        self._last_seq = item.seq
        return item


class InAppChannel:
    def __init__(self, db: Storage, clock: Clock, *, queue_size: int = 100) -> None:
        if queue_size < 1:
            raise ValueError("queue_size must be at least 1")
        self._db = db
        self._clock = clock
        self._queue_size = queue_size
        self._subscriptions: set[Subscription] = set()
        self._lock = threading.Lock()

    @property
    def name(self) -> str:
        return IN_APP

    @property
    def enabled(self) -> bool:
        return True

    async def send(self, notification: Notification) -> None:
        """Add to the inbox and tell subscribers. A repeat changes nothing."""
        rows = self._db.all(
            "INSERT INTO inbox(notification_id,delivered_us) VALUES (?,?)"
            " ON CONFLICT DO NOTHING RETURNING seq, delivered_us",
            (notification.notification_id, to_us(self._clock.now())),
        )
        if not rows:
            return
        item = InboxItem(rows[0]["seq"], notification, from_us(rows[0]["delivered_us"]), None)
        with self._lock:
            subscriptions = tuple(self._subscriptions)
        for subscription in subscriptions:
            subscription.publish(item)

    @asynccontextmanager
    async def subscribe(self, *, after_seq: int | None = None) -> AsyncIterator[Subscription]:
        """Follow new items. With ``after_seq``, first replay what came after it, with no gap."""
        subscription = Subscription(self, self._queue_size, after_seq)
        with self._lock:
            self._subscriptions.add(subscription)
        try:
            yield subscription
        finally:
            with self._lock:
                self._subscriptions.discard(subscription)

    def list(
        self,
        *,
        unread_only: bool = False,
        limit: int = 50,
        before_seq: int | None = None,
        hidden: Collection[str] = (),
    ) -> Sequence[InboxItem]:
        """Newest first. Pass the last ``seq`` as ``before_seq`` for the next page. ``hidden`` are
        the subjects that this reader doesn't want to see."""
        unread = " AND i.read_us IS NULL" if unread_only else ""
        leave_out, values = without(hidden)
        rows = self._db.all(
            f"{_SELECT} WHERE i.seq < ?{unread}{leave_out} ORDER BY i.seq DESC LIMIT ?",
            (NO_LIMIT if before_seq is None else before_seq, *values, max(limit, 0)),
        )
        return [_item(row) for row in rows]

    def after(self, seq: int, *, limit: int = _PAGE) -> Sequence[InboxItem]:
        """Items after ``seq``, oldest first, for a client that was away."""
        rows = self._db.all(
            f"{_SELECT} WHERE i.seq > ? ORDER BY i.seq LIMIT ?", (seq, max(limit, 0))
        )
        return [_item(row) for row in rows]

    def newest(self) -> int:
        """The ``seq`` of the newest item, or 0."""
        row = self._db.one("SELECT MAX(seq) AS seq FROM inbox")
        return 0 if row is None else row["seq"] or 0

    def unread_count(self, *, hidden: Collection[str] = ()) -> int:
        leave_out, values = without(hidden)
        row = self._db.one(
            "SELECT COUNT(*) AS n FROM inbox i JOIN notifications n USING (notification_id)"  # noqa: S608 - only question marks
            f" WHERE i.read_us IS NULL{leave_out}",
            values,
        )
        return int(row["n"]) if row else 0

    def mark_read(self, notification_ids: Iterable[str]) -> int:
        """Mark items read and return how many changed. The first read time is kept."""
        ids = tuple(dict.fromkeys(notification_ids))
        if not ids:
            return 0
        return self._db.execute(
            "UPDATE inbox SET read_us=? WHERE read_us IS NULL"  # noqa: S608 - only question marks
            f" AND notification_id IN ({marks(ids)})",
            (to_us(self._clock.now()), *ids),
        )


def _item(row: Row) -> InboxItem:
    return InboxItem(
        seq=row["seq"],
        notification=notification_from_row(row),
        delivered_at=from_us(row["delivered_us"]),
        read_at=None if row["read_us"] is None else from_us(row["read_us"]),
        subject=subject_of(row),
    )
