"""Sends what the outbox holds.

Each send runs as its own task and the loop never waits for one, so a channel that hangs can't
delay another. A row is claimed with a lease before its send. If the process dies in between, the
lease runs out and the row is sent again: outside channels may see a message twice, never zero
times, and the inbox ignores the repeat.
"""

# The queries join fixed pieces of SQL only; every value is bound.
# ruff: noqa: S608

from __future__ import annotations

import asyncio
import json
import logging
import random
import sqlite3
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..clock import Clock, to_us
from ..db import Database
from ..ops.audit import AuditLog
from ..ops.metrics import Metrics
from .base import Channel, ChannelError, Notification
from .inapp import IN_APP
from .outbox import notification_from_row, one_line
from .settings import redact

logger = logging.getLogger(__name__)

_DUE = (
    "(status='pending' AND next_attempt_us<=? OR status='sending' AND lease_until_us<=?)"
    " AND channel=?"
)


class RateLimited(ChannelError):
    """The service asked for a pause. The whole channel waits, not only this message."""

    def __init__(self, message: str, *, retry_after: timedelta) -> None:
        super().__init__(message)
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryPolicy:
    max_attempts: int = 8
    first_delay: timedelta = timedelta(seconds=2)
    """Doubles after each failure, up to ``longest_delay``."""
    longest_delay: timedelta = timedelta(minutes=5)
    max_age: timedelta = timedelta(hours=1)
    """Outside channels skip older messages, because a late price alert misleads."""
    send_timeout: timedelta = timedelta(seconds=15)
    lease: timedelta = timedelta(seconds=60)
    channel_limit: int = 4
    """Sends in flight at once for each channel."""
    poll_interval: timedelta = timedelta(seconds=1)
    """How often to look for retries and for work from other processes."""
    shutdown_grace: timedelta = timedelta(seconds=5)

    def __post_init__(self) -> None:
        if self.max_attempts < 1 or self.channel_limit < 1:
            raise ValueError("max_attempts and channel_limit must be at least 1")
        if self.lease <= self.send_timeout:
            raise ValueError("lease must be longer than send_timeout, or a slow send goes twice")


@dataclass(frozen=True, slots=True)
class _Claim:
    notification: Notification
    channel: str
    attempt: int
    """Also proves ownership: a later claim of the same row has a higher number."""


class Dispatcher:
    """Give it its own ``Database``, so that other threads' transactions never hold it up.

    Every dispatcher on one file needs the same channels, since each skips names it doesn't know.
    ``audit`` must use the same ``Database`` object, to commit together with the dead letter.
    """

    def __init__(
        self,
        db: Database,
        clock: Clock,
        channels: Iterable[Channel],
        metrics: Metrics,
        audit: AuditLog,
        *,
        policy: DeliveryPolicy | None = None,
        rng: Callable[[], float] = random.random,
    ) -> None:
        if audit._db is not db:
            raise ValueError("audit must use the dispatcher's own Database")
        ordered = sorted(channels, key=lambda c: c.name != IN_APP)  # the inbox always goes first
        self._channels = {channel.name: channel for channel in ordered}
        if len(self._channels) != len(ordered):
            raise ValueError("two channels have the same name")
        self._db = db
        self._clock = clock
        self._metrics = metrics
        self._audit = audit
        self._policy = policy or DeliveryPolicy()
        self._rng = rng
        self._in_flight: dict[str, set[asyncio.Task[None]]] = {n: set() for n in self._channels}
        self._abandoned: set[asyncio.Task[None]] = set()
        self._paused_until: dict[str, datetime] = {}
        self._waker: tuple[asyncio.AbstractEventLoop, asyncio.Event] | None = None

    def wake(self) -> None:
        """Look for work now. Safe from any thread; call it after the enqueue has committed."""
        if self._waker is not None:
            loop, event = self._waker
            with suppress(RuntimeError):  # the loop has closed
                loop.call_soon_threadsafe(event.set)

    async def run_once(self) -> int:
        """Send everything that is due, wait for it, and return the number of attempts."""
        attempts = 0
        while True:
            attempts += self._start_due()
            tasks = self._tasks()
            if not tasks:
                return attempts
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)

    async def run(self, stop: asyncio.Event) -> None:
        """Send until ``stop`` is set, then finish what is in flight or give it back."""
        if self._waker is not None:
            raise RuntimeError("the dispatcher is already running")
        event = asyncio.Event()
        self._waker = (asyncio.get_running_loop(), event)
        stopper = asyncio.create_task(stop.wait())
        stopper.add_done_callback(lambda _: event.set())
        try:
            while not stop.is_set():
                event.clear()
                try:
                    self._start_due()
                except Exception as exc:  # a busy database now must not end delivery for good
                    logger.error("could not look for due notifications: %s", type(exc).__name__)
                with suppress(TimeoutError):
                    await asyncio.wait_for(event.wait(), self._policy.poll_interval.total_seconds())
        finally:
            stopper.cancel()
            self._waker = None
            await self._finish()

    async def _finish(self) -> None:
        tasks = self._tasks()
        if not tasks:
            return
        _, late = await asyncio.wait(tasks, timeout=self._policy.shutdown_grace.total_seconds())
        for task in late:
            task.cancel()
        if late:
            await asyncio.wait(late)

    def _tasks(self) -> set[asyncio.Task[None]]:
        return set().union(*self._in_flight.values())

    def _start_due(self) -> int:
        self._skip_unusable()
        started = 0
        now = self._clock.now()
        for name, channel in self._channels.items():
            if name in self._paused_until and now < self._paused_until[name]:
                continue  # Also holds what was queued after the channel asked us to wait.
            tasks = self._in_flight[name]
            free = self._policy.channel_limit - len(tasks)
            for claim in self._claim(name, free) if free and channel.enabled else ():
                task = asyncio.create_task(self._deliver(channel, claim))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
                task.add_done_callback(lambda _: self.wake())
                started += 1
        return started

    def _skip_unusable(self) -> None:
        """Drop rows for channels that are off, so adding a key later can't send a flood."""
        usable = json.dumps([name for name, c in self._channels.items() if c.enabled])
        now_us = to_us(self._clock.now())
        where = (
            "(status='pending' OR status='sending' AND lease_until_us<=?)"
            " AND channel NOT IN (SELECT value FROM json_each(?))"
        )
        if self._db.one(f"SELECT 1 FROM deliveries WHERE {where} LIMIT 1", (now_us, usable)):
            rows = self._db.all(
                "UPDATE deliveries SET status='skipped', lease_until_us=NULL,"
                f" last_error='channel is off', updated_us=? WHERE {where} RETURNING channel",
                (now_us, now_us, usable),
            )
            for row in rows:
                self._count(row["channel"], "skipped")

    def _claim(self, name: str, limit: int) -> list[_Claim]:
        now = self._clock.now()
        now_us = to_us(now)
        due = (now_us, now_us, name)
        # A plain read first: an idle dispatcher must not keep taking the write lock.
        if self._db.one(f"SELECT 1 FROM deliveries WHERE {_DUE} LIMIT 1", due) is None:
            return []
        with self._db.transaction():
            stale = 0
            if name != IN_APP:
                stale = self._db.execute(
                    "UPDATE deliveries SET status='skipped', lease_until_us=NULL,"
                    f" last_error='too old to send', updated_us=? WHERE {_DUE}"
                    " AND (SELECT created_us FROM notifications n"
                    " WHERE n.notification_id=deliveries.notification_id)<?",
                    (now_us, *due, to_us(now - self._policy.max_age)),
                )
            crashed = self._db.all(
                f"SELECT notification_id, attempts FROM deliveries WHERE {_DUE}"
                " AND status='sending' AND attempts>=?",
                (*due, self._policy.max_attempts),
            )
            for row in crashed:
                self._bury(row["notification_id"], name, row["attempts"], "no result was saved")
            rows = self._db.all(
                "UPDATE deliveries SET status='sending', attempts=attempts+1, lease_until_us=?,"
                " updated_us=? WHERE rowid IN (SELECT rowid FROM deliveries"
                f" WHERE {_DUE} ORDER BY next_attempt_us, rowid LIMIT ?)"
                " RETURNING notification_id, attempts, rowid AS position",
                (to_us(now + self._policy.lease), now_us, *due, limit),
            )
            claims = [
                _Claim(self._load(row["notification_id"]), name, row["attempts"])
                for row in sorted(rows, key=lambda r: int(r["position"]))
            ]
        self._count(name, "stale", stale)
        self._count(name, "dead", len(crashed))
        return claims

    def _load(self, notification_id: str) -> Notification:
        row = self._db.one(
            "SELECT * FROM notifications WHERE notification_id=?", (notification_id,)
        )
        if row is None:
            raise LookupError("a delivery has no notification")
        return notification_from_row(row)

    async def _deliver(self, channel: Channel, claim: _Claim) -> None:
        try:
            error = await self._send(channel, claim.notification)
        except asyncio.CancelledError:
            self._save(claim, None, released=True)
            raise
        self._save(claim, error)

    async def _send(self, channel: Channel, notification: Notification) -> BaseException | None:
        """Send and return what went wrong. A send that ignores its cancellation is left behind."""
        timeout = self._policy.send_timeout.total_seconds()

        async def send() -> None:
            await channel.send(notification)

        task = asyncio.create_task(send())
        try:
            await asyncio.wait({task}, timeout=timeout)
            if not task.done():
                return ChannelError(f"no answer within {timeout:g} s")
            if task.cancelled():
                return ChannelError("the send was cancelled")
            return task.exception()
        finally:
            if not task.done():
                self._abandoned.add(task)
                task.add_done_callback(self._forget)
                task.cancel()

    def _forget(self, task: asyncio.Task[None]) -> None:
        self._abandoned.discard(task)
        if not task.cancelled():
            task.exception()  # marks it as seen; the timeout is already recorded

    def _save(self, claim: _Claim, error: BaseException | None, *, released: bool = False) -> None:
        try:
            if released:
                result = self._reschedule(claim, "stopped during the send", timedelta(0))
            elif error is None:
                result = self._mark_sent(claim)
            else:
                result = self._fail(claim, error)
        except sqlite3.Error as exc:  # the lease runs out and the row is tried again
            logger.error(
                "could not save the result of %s on %s: %s",
                claim.notification.notification_id,
                claim.channel,
                type(exc).__name__,
            )
        else:
            self._count(claim.channel, result)

    def _mark_sent(self, claim: _Claim) -> str:
        changed = self._db.execute(
            "UPDATE deliveries SET status='sent', lease_until_us=NULL, last_error=NULL,"
            " updated_us=? WHERE notification_id=? AND channel=? AND status='sending'"
            " AND attempts=?",
            (to_us(self._clock.now()), *_key(claim)),
        )
        return "sent" if changed else "lease_lost"

    def _fail(self, claim: _Claim, error: BaseException) -> str:
        known = isinstance(error, ChannelError)
        # Only the type of an unplanned error: its text could hold anything, a key included.
        reason = redact(str(error)) if known else f"unexpected {type(error).__name__}"
        reason = one_line(reason, 300)
        retryable = error.retryable if isinstance(error, ChannelError) else True
        pause = error.retry_after if isinstance(error, RateLimited) else timedelta(0)
        if pause:
            self._pause(claim.channel, pause)
        if retryable and claim.attempt < self._policy.max_attempts:
            return self._reschedule(claim, reason, max(self._backoff(claim.attempt), pause))
        with self._db.transaction(durable=True):
            if not self._owns(claim):
                return "lease_lost"
            self._bury(claim.notification.notification_id, claim.channel, claim.attempt, reason)
        return "dead"

    def _backoff(self, attempt: int) -> timedelta:
        """Half fixed, half random, so that many failures don't all come back together."""
        doubled: timedelta = self._policy.first_delay * 2 ** min(attempt - 1, 20)
        return min(doubled, self._policy.longest_delay) * (0.5 + 0.5 * self._rng())

    def _reschedule(self, claim: _Claim, reason: str, delay: timedelta) -> str:
        now = self._clock.now()
        changed = self._db.execute(
            "UPDATE deliveries SET status='pending', lease_until_us=NULL, last_error=?,"
            " next_attempt_us=?, updated_us=? WHERE notification_id=? AND channel=?"
            " AND status='sending' AND attempts=?",
            (reason, to_us(now + delay), to_us(now), *_key(claim)),
        )
        return "retry" if changed else "lease_lost"

    def _pause(self, channel: str, pause: timedelta) -> None:
        now = self._clock.now()
        # A later, shorter "wait" must not end an earlier, longer one.
        until = self._paused_until[channel] = max(now + pause, self._paused_until.get(channel, now))
        until_us = to_us(until)
        self._db.execute(
            "UPDATE deliveries SET next_attempt_us=? WHERE channel=? AND status='pending'"
            " AND next_attempt_us<?",
            (until_us, channel, until_us),
        )

    def _owns(self, claim: _Claim) -> bool:
        return (
            self._db.one(
                "SELECT 1 FROM deliveries WHERE notification_id=? AND channel=?"
                " AND status='sending' AND attempts=?",
                _key(claim),
            )
            is not None
        )

    def _bury(self, notification_id: str, channel: str, attempts: int, reason: str) -> None:
        """Give up on one delivery. Runs inside the caller's transaction."""
        self._db.execute(
            "UPDATE deliveries SET status='dead', lease_until_us=NULL, last_error=?, updated_us=?"
            " WHERE notification_id=? AND channel=?",
            (reason, to_us(self._clock.now()), notification_id, channel),
        )
        self._audit.record(
            "dispatcher",
            "notification.dead",
            notification_id,
            {"channel": channel, "attempts": attempts, "error": reason},
        )
        logger.warning("gave up on %s for %s: %s", channel, notification_id, reason)

    def _count(self, channel: str, result: str, amount: int = 1) -> None:
        if amount:
            self._metrics.deliveries.labels(channel=channel, result=result).inc(amount)


def _key(claim: _Claim) -> tuple[str, str, int]:
    return (claim.notification.notification_id, claim.channel, claim.attempt)
