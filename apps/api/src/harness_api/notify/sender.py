"""Posts what waits for the webhooks, and tries again when it didn't arrive.

A delivery is claimed before it is sent: its next try is put a minute ahead. If this process dies in
between, that try comes, so a receiver may get a message twice and never not at all. ``webhook-id``
is then the same.

Every webhook has a few places of its own, so one that hangs doesn't hold up the others.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from uuid import uuid4

import structlog
from harness_monitoring.notify.base import ChannelError
from harness_monitoring.notify.webhook import SignedPost
from prometheus_client import Counter as Metric
from sqlalchemy import func, select, update

from harness_api.context import Caller, acting_as
from harness_api.db import OrganisationRow, Sessions, WebhookDeliveryRow, WebhookEndpointRow
from harness_api.notify.feed import Feed
from harness_api.notify.texts import Notice
from harness_api.notify.webhooks import Webhooks, drop_waiting
from harness_api.tenancy import across, current_organisation

log = structlog.get_logger("harness_api.webhooks")

SENT = Metric("webhook_deliveries_total", "Tries to send, by how they ended", ["result"])

WAITS = tuple(
    timedelta(seconds=seconds)
    for seconds in (10, 60, 5 * 60, 30 * 60, 2 * 3600, 6 * 3600, 12 * 3600)
)
"""Before each new try. After the last one, about 21 hours on, a delivery has failed."""
GIVE_UP_AFTER = timedelta(hours=18)
"""A webhook that let nothing through for that long, and used up all tries, is switched off."""
_LEASE = timedelta(minutes=1)
_AT_ONCE = 50
_EACH = 5
_KEPT_TRIES = 20
_POLL_SECONDS = 2.0


class WebhookSender:
    def __init__(
        self,
        sessions: Sessions,
        webhooks: Webhooks,
        feed: Feed,
        post: SignedPost,
        *,
        poll_seconds: float = _POLL_SECONDS,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        spread: Callable[[], float] = random.random,
    ) -> None:
        self._sessions = sessions
        self._webhooks = webhooks
        self._feed = feed
        self._post = post
        self._poll = poll_seconds
        self._clock = clock
        self._spread = spread
        self._news = asyncio.Event()
        self._sending: dict[str, asyncio.Task[None]] = {}
        self._busy: Counter[str] = Counter()
        webhooks.on_queued = self.wake

    def wake(self) -> None:
        self._news.set()

    async def run(self) -> None:
        try:
            while True:
                self._news.clear()
                try:
                    await self.start_due()
                except Exception:  # the database may be away; the next round tries again
                    log.exception("webhooks_failed")
                try:
                    async with asyncio.timeout(self._poll):
                        await self._news.wait()
                except TimeoutError:
                    pass
        finally:
            for task in self._sending.values():
                task.cancel()
            await asyncio.gather(*self._sending.values(), return_exceptions=True)

    async def send_all(self) -> None:
        """Everything that is due now. For tests."""
        while await self.start_due() or self._sending:
            await asyncio.gather(*self._sending.values())

    async def start_due(self) -> int:
        """Begin to send what is due, as far as there is room."""
        room = _AT_ONCE - len(self._sending)
        if room <= 0:
            return 0
        full = [webhook for webhook, count in self._busy.items() if count >= _EACH]
        row = WebhookDeliveryRow
        waiting = (
            select(
                row.id,
                row.organisation_id,
                row.webhook_id,
                func.row_number()
                .over(partition_by=row.webhook_id, order_by=(row.next_at, row.seq))
                .label("place"),
            )
            .where(
                row.status == "waiting",
                row.next_at <= self._clock(),
                row.webhook_id.not_in(full),
                row.id.not_in(list(self._sending)),
                row.organisation_id.in_(
                    select(OrganisationRow.id).where(OrganisationRow.suspended_at.is_(None))
                ),
            )
            .subquery()
        )
        with across("webhooks"):
            async with self._sessions() as session:
                due = (
                    await session.execute(
                        select(waiting.c.id, waiting.c.organisation_id, waiting.c.webhook_id)
                        .where(waiting.c.place <= _EACH)
                        .order_by(waiting.c.place)
                        .limit(room)
                    )
                ).all()
        started = 0
        for delivery_id, organisation, webhook_id in due:
            if delivery_id in self._sending or self._busy[webhook_id] >= _EACH:
                continue
            self._busy[webhook_id] += 1
            task = asyncio.create_task(self._deliver(delivery_id, organisation))
            self._sending[delivery_id] = task
            task.add_done_callback(partial(self._done, delivery_id, webhook_id))
            started += 1
        return started

    def _done(self, delivery_id: str, webhook_id: str, _: object) -> None:
        self._sending.pop(delivery_id, None)
        self._busy[webhook_id] -= 1
        if self._busy[webhook_id] <= 0:
            del self._busy[webhook_id]
        self.wake()

    async def _deliver(self, delivery_id: str, organisation: str) -> None:
        with acting_as(Caller(organisation_id=organisation)):
            try:
                await self._send(delivery_id)
            except Exception:  # its lease runs out, and then it is tried again
                log.exception("webhook_not_sent", delivery=delivery_id)

    async def _send(self, delivery_id: str) -> None:
        now = self._clock()
        row = WebhookDeliveryRow
        async with self._sessions.begin() as session:
            claimed = (
                await session.execute(
                    update(row)
                    .where(row.id == delivery_id, row.status == "waiting", row.next_at <= now)
                    .values(attempts=row.attempts + 1, next_at=now + _LEASE)
                    .returning(row.webhook_id, row.event_id, row.body, row.attempts)
                    .execution_options(synchronize_session=False)
                )
            ).one_or_none()
            if claimed is None:  # another process has it
                return
            sealed = await session.scalar(
                select(WebhookEndpointRow.sealed).where(
                    WebhookEndpointRow.id == claimed.webhook_id, WebhookEndpointRow.enabled
                )
            )
            if sealed is None:
                # It was switched off while this one was being queued.
                await drop_waiting(session, claimed.webhook_id, now)
                return
        status: int | None = None
        pause = timedelta(0)
        final = False
        started = time.monotonic()
        try:
            url, keys = self._webhooks.open(claimed.webhook_id, sealed, now)
            answer = await self._post.send(url, keys, claimed.event_id, claimed.body.encode())
        except LookupError:
            error, final = "A key on the server was changed. Add this webhook again.", True
        except ChannelError as failure:  # its text never holds a secret or an address
            error, final = f"{str(failure)[0].upper()}{str(failure)[1:]}.", not failure.retryable
        else:
            status, pause = answer.status, answer.retry_after
            error = "" if 200 <= status < 300 else f"The receiver answered {status}."
            final = status == 410 or 300 <= status < 400
        tried = {
            "at": now.isoformat(),
            "status": status,
            "error": error or None,
            "ms": round((time.monotonic() - started) * 1000),
        }
        await self._save(claimed, tried, final=final, gone=status == 410, pause=pause)

    async def _save(
        self, claimed: Any, tried: dict[str, Any], *, final: bool, gone: bool, pause: timedelta
    ) -> None:
        now = self._clock()
        error, attempt = tried["error"], claimed.attempts
        delivery, webhook = WebhookDeliveryRow, WebhookEndpointRow
        stopped = None
        async with self._sessions.begin() as session:
            saved = await session.scalar(
                select(delivery).where(
                    delivery.webhook_id == claimed.webhook_id,
                    delivery.event_id == claimed.event_id,
                    delivery.status == "waiting",
                    delivery.attempts == attempt,
                )
            )
            if saved is None:  # switched off, removed or claimed again in the meantime
                return
            saved.tries = [*saved.tries, tried][-_KEPT_TRIES:]
            saved.error = error
            endpoint = (
                await session.scalars(select(webhook).where(webhook.id == claimed.webhook_id))
            ).one()
            if error is None:
                saved.status, saved.finished_at = "delivered", now
                if endpoint.failing_since is not None:
                    endpoint.failing_since = None
            else:
                since = endpoint.failing_since = endpoint.failing_since or now
                used_up = attempt > len(WAITS)
                if final or used_up:
                    saved.status, saved.finished_at = "failed", now
                else:
                    wait = WAITS[attempt - 1] * (1 + 0.2 * self._spread())
                    saved.next_at = now + max(wait, pause)
                if gone:
                    stopped = "It answered 410, which says that nothing should be sent there."
                elif used_up and now - since >= GIVE_UP_AFTER:
                    stopped = "Nothing arrived there for most of a day."
            if stopped is not None and endpoint.enabled:
                endpoint.enabled, endpoint.stopped, endpoint.changed_at = False, stopped, now
                await session.flush()
                await drop_waiting(session, endpoint.id, now)
                await self._feed.add(
                    session, [_notice(endpoint.host, stopped, now, endpoint.id)], admins_only=True
                )
            result = saved.status if saved.status != "waiting" else "retry"
        SENT.labels(result).inc()
        if stopped is not None:
            self._feed.tell(current_organisation())
            log.warning("webhook_switched_off", webhook=claimed.webhook_id, reason=stopped)


def _notice(host: str, why: str, at: datetime, webhook_id: str) -> Notice:
    return Notice(
        event_id=uuid4().hex,
        type="webhook.stopped.v1",
        kind="system",
        severity="warning",
        title=f"The webhook to {host} was switched off",
        body=f"{why} Repair the receiver, then switch the webhook on again.",
        instrument_id=None,
        ref_id=webhook_id,
        is_sample=False,
        at=at,
    )
