"""An organisation's own addresses that are told of its events. An admin sets them.

The address and the key that signs each message are kept encrypted. Of the address only the host is
shown again, because the rest of it is often a secret too. The key is shown once, and can be changed
at any time: the one before goes on signing beside it for a day, or stops at once.

What is sent, and how it is tried again, is in ``sender``.
"""

from __future__ import annotations

import base64
import secrets
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import orjson
from harness_monitoring.notify.settings import SIGNING_KEY_PREFIX, WebhookSettings
from harness_monitoring.notify.webhook import SignedPost
from pydantic import SecretStr, ValidationError
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.alert_targets import Vault
from harness_api.audit import Audit
from harness_api.db import Sessions, WebhookDeliveryRow, WebhookEndpointRow
from harness_api.http import ApiError
from harness_api.tenancy import current_organisation

MOST = 10
KEEP = timedelta(days=30)
OLD_KEY_LASTS = timedelta(days=1)
PAGE = 50
TEST = "webhook.test.v1"

EVENTS: Mapping[str, str] = {
    "order.accepted.v1": "A paper order was accepted and waits",
    "order.triggered.v1": "A stop order reached its trigger price",
    "order.modified.v1": "The quantity or price of a waiting paper order was changed",
    "order.partially_filled.v1": "A part of a paper order was filled",
    "order.filled.v1": "A paper order was filled whole",
    "order.canceled.v1": "A paper order was cancelled",
    "order.expired.v1": "A paper order ended without a fill",
    "order.denied.v1": "A paper order was refused by the risk limits",
    "order.rejected.v1": "A paper order was rejected after the limits",
    "order.unknown.v1": "The state of a paper order is not known",
    "trading_state.changed.v1": "Paper trading was stopped, reduced or allowed again",
    "limits.changed.v1": "The risk limits were changed",
    "strategy.paused.v1": "A strategy used up its automatic fills",
    "strategy.resumed.v1": "A strategy may go on",
    "shares.split.v1": "A split or bonus changed the shares held",
    "alert.raised.v1": "An alert was triggered",
}
"""What a webhook may ask for. ``docs/events`` has the shape of each one's ``data``."""


class Webhooks:
    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        key: SecretStr | None,
        post: SignedPost,
        *,
        sample: bool,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._vault = Vault(key, "webhooks")
        self._post = post
        self._sample = sample
        self._clock = clock
        self.on_queued: Callable[[], None] = lambda: None

    # --- what an admin sees and does ------------------------------------------------------------

    async def view(self) -> dict[str, Any]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(WebhookEndpointRow).order_by(
                    WebhookEndpointRow.created_at, WebhookEndpointRow.id
                )
            )
            found = [_endpoint(row) for row in rows]
        return {
            "available": self._vault.ready,
            "most": MOST,
            "events": [{"type": name, "about": about} for name, about in EVENTS.items()],
            "webhooks": found,
        }

    async def create(self, url: str, events: Sequence[str], name: str) -> tuple[str, str]:
        """The id and the key that signs each message. This is the only time that it can be read."""
        self._vault.require()
        key = _new_key()
        _check_url(url, key)
        if (why := await self._post.refusal(url)) is not None:
            raise ApiError(409, "conflict", why)
        webhook_id, now = uuid4().hex, self._clock()
        async with self._sessions.begin() as session:
            # The audit row comes first and keeps two of these from running at once.
            await self._audit.add(
                session,
                "webhook.create",
                target=webhook_id,
                after={"host": urlsplit(url).hostname, "events": list(events)},
            )
            count = await session.scalar(select(func.count()).select_from(WebhookEndpointRow))
            if (count or 0) >= MOST:
                raise ApiError(409, "conflict", f"There are {MOST} webhooks already. Remove one.")
            await session.execute(
                insert(WebhookEndpointRow).values(
                    id=webhook_id,
                    name=name,
                    host=urlsplit(url).hostname or "",
                    sealed=self._vault.close({"url": url, "key": key}, _bound(webhook_id)),
                    events=list(dict.fromkeys(events)),
                    enabled=True,
                    created_at=now,
                    changed_at=now,
                )
            )
        return webhook_id, key

    async def change(
        self,
        webhook_id: str,
        *,
        enabled: bool | None = None,
        events: Sequence[str] | None = None,
        name: str | None = None,
    ) -> None:
        """Switched off, it gets nothing of what happens until it is on again."""
        values: dict[str, Any] = {}
        if events is not None:
            values["events"] = list(dict.fromkeys(events))
        if name is not None:
            values["name"] = name
        async with self._sessions.begin() as session:
            row = await self._find(session, webhook_id)
            if enabled is not None and enabled != row.enabled:
                values |= {"enabled": enabled, "failing_since": None, "stopped": None}
            if not values:
                return
            await self._audit.add(
                session,
                "webhook.change",
                target=webhook_id,
                after={k: v for k, v in values.items() if k in ("enabled", "events", "name")},
            )
            await session.execute(
                update(WebhookEndpointRow)
                .where(WebhookEndpointRow.id == webhook_id)
                .values(**values, changed_at=self._clock())
            )
            if values.get("enabled") is False:
                await drop_waiting(session, webhook_id, self._clock())

    async def new_key(self, webhook_id: str, *, end_old_now: bool) -> str:
        key, now = _new_key(), self._clock()
        async with self._sessions.begin() as session:
            row = await self._find(session, webhook_id)
            await self._audit.add(
                session, "webhook.new_key", target=webhook_id, after={"end_old_now": end_old_now}
            )
            saved = self._vault.open(row.sealed, _bound(webhook_id))
            if saved is None:
                raise ApiError(
                    409, "conflict", "A key on the server was changed. Add this webhook again."
                )
            values = {"url": saved["url"], "key": key}
            if not end_old_now:
                until = now + OLD_KEY_LASTS
                values |= {"old_key": saved["key"], "old_until": until.isoformat()}
            await session.execute(
                update(WebhookEndpointRow)
                .where(WebhookEndpointRow.id == webhook_id)
                .values(sealed=self._vault.close(values, _bound(webhook_id)), changed_at=now)
            )
        return key

    async def remove(self, webhook_id: str) -> None:
        """With its log. What still waits is not sent."""
        async with self._sessions.begin() as session:
            row = await self._find(session, webhook_id)
            await self._audit.add(
                session, "webhook.remove", target=webhook_id, before={"host": row.host}
            )
            await session.execute(
                delete(WebhookDeliveryRow).where(WebhookDeliveryRow.webhook_id == webhook_id)
            )
            await session.execute(
                delete(WebhookEndpointRow).where(WebhookEndpointRow.id == webhook_id)
            )

    async def test(self, webhook_id: str) -> str:
        """Queue a message with made-up data. Returns the id of the delivery, to look it up."""
        now = self._clock()
        async with self._sessions.begin() as session:
            row = await self._find(session, webhook_id, on=True)
            delivery = _delivery(
                row.id, uuid4().hex, TEST, now, {"message": "It works."}, sample=self._sample
            )
            await session.execute(insert(WebhookDeliveryRow).values(delivery))
        self.on_queued()
        return str(delivery["id"])

    # --- the log --------------------------------------------------------------------------------

    async def deliveries(self, webhook_id: str, before: int | None = None) -> dict[str, Any]:
        """Newest first."""
        query = select(WebhookDeliveryRow).where(WebhookDeliveryRow.webhook_id == webhook_id)
        if before is not None:
            query = query.where(WebhookDeliveryRow.seq < before)
        async with self._sessions() as session:
            await self._find(session, webhook_id)
            rows = (
                await session.scalars(query.order_by(WebhookDeliveryRow.seq.desc()).limit(PAGE + 1))
            ).all()
        shown = rows[:PAGE]
        return {
            "deliveries": [_logged(row) for row in shown],
            "next": shown[-1].seq if len(rows) > PAGE else None,
        }

    async def again(self, webhook_id: str, delivery_id: str) -> None:
        """Send one that failed or arrived once more, with the same id and the same words."""
        async with self._sessions.begin() as session:
            await self._find(session, webhook_id, on=True)
            changed = await session.scalar(
                update(WebhookDeliveryRow)
                .where(
                    WebhookDeliveryRow.id == delivery_id,
                    WebhookDeliveryRow.webhook_id == webhook_id,
                    WebhookDeliveryRow.status != "waiting",
                )
                .values(status="waiting", attempts=0, next_at=self._clock(), finished_at=None)
                .returning(WebhookDeliveryRow.id)
            )
            if changed is None:
                there = await session.scalar(
                    select(WebhookDeliveryRow.id).where(
                        WebhookDeliveryRow.id == delivery_id,
                        WebhookDeliveryRow.webhook_id == webhook_id,
                    )
                )
                if there is None:
                    raise ApiError(404, "not_found", "There is no such delivery.")
                raise ApiError(409, "conflict", "It is still waiting to be sent.")
        self.on_queued()

    # --- for the app ----------------------------------------------------------------------------

    async def queue(self, session: AsyncSession, events: Sequence[Outgoing]) -> int:
        """One delivery for each webhook of the caller's organisation that asked for the event, in
        the caller's transaction. Call ``on_queued`` after the commit."""
        if not events:
            return 0
        rows = await session.execute(
            select(WebhookEndpointRow.id, WebhookEndpointRow.events).where(
                WebhookEndpointRow.enabled
            )
        )
        known = {
            (row.webhook_id, row.event_id)
            for row in await session.execute(
                select(WebhookDeliveryRow.webhook_id, WebhookDeliveryRow.event_id).where(
                    WebhookDeliveryRow.event_id.in_([event.id for event in events])
                )
            )
        }
        wanted = [
            _delivery(
                row.id,
                event.id,
                event.type,
                event.at,
                event.data,
                account_id=event.account_id,
                sequence=event.sequence,
                sample=event.is_sample,
            )
            for row in rows
            for event in events
            if event.type in row.events and (row.id, event.id) not in known
        ]
        if wanted:
            await session.execute(insert(WebhookDeliveryRow), wanted)
        return len(wanted)

    def open(self, webhook_id: str, sealed: str, now: datetime) -> tuple[str, tuple[str, ...]]:
        """The address and the keys that sign now. ``LookupError`` when they can't be read."""
        saved = self._vault.open(sealed, _bound(webhook_id))
        if saved is None:
            raise LookupError
        keys: tuple[str, ...] = (saved["key"],)
        if (old := saved.get("old_key")) and datetime.fromisoformat(saved["old_until"]) > now:
            keys += (old,)
        return saved["url"], keys

    async def prune(self) -> None:
        """Of the caller's organisation."""
        async with self._sessions.begin() as session:
            await session.execute(
                delete(WebhookDeliveryRow).where(
                    WebhookDeliveryRow.finished_at < self._clock() - KEEP
                )
            )

    async def _find(
        self, session: AsyncSession, webhook_id: str, *, on: bool = False
    ) -> WebhookEndpointRow:
        row: WebhookEndpointRow | None = await session.scalar(
            select(WebhookEndpointRow).where(WebhookEndpointRow.id == webhook_id)
        )
        if row is None:
            raise ApiError(404, "not_found", "There is no such webhook.")
        if on and not row.enabled:
            raise ApiError(409, "conflict", "Switch the webhook on first.")
        return row


class Outgoing:
    """An event on its way to the webhooks."""

    __slots__ = ("account_id", "at", "data", "id", "is_sample", "sequence", "type")

    def __init__(
        self,
        id: str,
        type: str,
        at: datetime,
        data: dict[str, Any],
        *,
        account_id: str | None = None,
        sequence: int | None = None,
        is_sample: bool,
    ) -> None:
        self.id = id
        self.type = type
        self.at = at
        self.data = data
        self.account_id = account_id
        self.sequence = sequence
        self.is_sample = is_sample


async def drop_waiting(session: AsyncSession, webhook_id: str, now: datetime) -> None:
    """When it is switched off, so that switching it on later sends no flood of old events."""
    await session.execute(
        update(WebhookDeliveryRow)
        .where(WebhookDeliveryRow.webhook_id == webhook_id, WebhookDeliveryRow.status == "waiting")
        .values(status="failed", error="The webhook was switched off.", finished_at=now)
        .execution_options(synchronize_session=False)
    )


def _delivery(
    webhook_id: str,
    event_id: str,
    event_type: str,
    at: datetime,
    data: dict[str, Any],
    *,
    account_id: str | None = None,
    sequence: int | None = None,
    sample: bool,
) -> dict[str, Any]:
    body = {
        "id": event_id,
        "type": event_type,
        "timestamp": at,
        "account_id": account_id,
        "sequence": sequence,
        "is_sample": sample,
        "data": data,
    }
    now = datetime.now(UTC)
    return {
        "id": uuid4().hex,
        "organisation_id": current_organisation(),
        "webhook_id": webhook_id,
        "event_id": event_id,
        "type": event_type,
        "body": orjson.dumps(body).decode(),  # the bytes that are signed, the same at each try
        "status": "waiting",
        "attempts": 0,
        "next_at": now,
        "tries": [],
        "created_at": now,
    }


def _check_url(url: str, key: str) -> None:
    try:
        WebhookSettings.model_validate({"enabled": True, "url": url, "signing_key": key})
    except ValidationError as error:
        why = error.errors(include_input=False, include_url=False, include_context=False)[0]
    else:
        return
    # Raised here, not in the handler: pydantic's error keeps the raw values.
    raise ApiError(422, "invalid_request", why["msg"].removeprefix("Value error, "))


def _new_key() -> str:
    return SIGNING_KEY_PREFIX + base64.b64encode(secrets.token_bytes(32)).decode()


def _bound(webhook_id: str) -> str:
    return f"webhook:{webhook_id}"


def _endpoint(row: WebhookEndpointRow) -> dict[str, Any]:
    names = ("id", "name", "host", "events", "enabled", "created_at", "failing_since", "stopped")
    return {name: getattr(row, name) for name in names}


def _logged(row: WebhookDeliveryRow) -> dict[str, Any]:
    names = ("id", "seq", "event_id", "type", "status", "attempts", "error", "tries", "created_at")
    return {
        **{name: getattr(row, name) for name in names},
        "next_at": row.next_at if row.status == "waiting" else None,
        "finished_at": row.finished_at,
        "body": orjson.loads(row.body),
    }
