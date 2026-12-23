"""Shared pieces for the notify and health tests, and a guard that keeps them off the network."""

from __future__ import annotations

import socket
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import pytest

from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.notify.base import Channel, Notification
from harness_monitoring.notify.dispatcher import DeliveryPolicy, Dispatcher
from harness_monitoring.notify.outbox import Outbox
from harness_monitoring.ops.audit import AuditLog
from harness_monitoring.ops.metrics import Metrics

TOKEN = "123456:SECRET-telegram-token"  # noqa: S105 - made up
PASSWORD = "SECRET-mail-password"  # noqa: S105 - made up  # pragma: allowlist secret
VAPID_KEY = "SECRET-vapid-key"
SIGNING_KEY = "whsec_SECRETSECRETSECRETSECRETSECRETSECRETSECR"  # pragma: allowlist secret


class NetworkUsed(BaseException):
    """Not an ``Exception``, so no error handling under test can hide it."""


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        raise NetworkUsed

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, refuse)
    for name in ("create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, refuse)


class FakeChannel:
    """Records sends. ``behave`` may raise or wait, to act out a failure."""

    def __init__(
        self,
        name: str = "fake",
        behave: Callable[[Notification], Awaitable[None]] | None = None,
        *,
        enabled: bool = True,
    ) -> None:
        self.name = name
        self.enabled = enabled
        self.behave = behave
        self.sent: list[Notification] = []

    async def send(self, notification: Notification) -> None:
        if self.behave is not None:
            await self.behave(notification)
        self.sent.append(notification)


def failing(error: BaseException) -> Callable[[Notification], Awaitable[None]]:
    async def behave(_: Notification) -> None:
        raise error

    return behave


QUICK = DeliveryPolicy(
    send_timeout=timedelta(milliseconds=50),
    poll_interval=timedelta(milliseconds=20),
    shutdown_grace=timedelta(milliseconds=50),
)


def make_dispatcher(
    db: Database,
    clock: ManualClock,
    *channels: Channel,
    policy: DeliveryPolicy | None = None,
    metrics: Metrics | None = None,
    jitter: float = 1.0,
) -> Dispatcher:
    return Dispatcher(
        db,
        clock,
        channels,
        metrics or Metrics(),
        AuditLog(db, clock),
        policy=policy,
        rng=lambda: jitter,
    )


def enqueue(
    db: Database,
    clock: ManualClock,
    *channels: str,
    key: str = "k1",
    title: str = "RELIANCE above 3000",
    body: str = "Last price 3001.50",
) -> str:
    notification_id = Outbox(db, clock).enqueue(
        dedupe_key=key,
        kind="alert",
        title=title,
        body=body,
        severity="warning",
        channels=channels or ("fake",),
    )
    assert notification_id is not None
    return notification_id


def delivery(db: Database, notification_id: str, channel: str = "fake") -> dict[str, Any]:
    row = db.one(
        "SELECT * FROM deliveries WHERE notification_id=? AND channel=?",
        (notification_id, channel),
    )
    assert row is not None
    return dict(row)


def note(clock: ManualClock, **changes: Any) -> Notification:
    values: dict[str, Any] = {
        "notification_id": "a" * 32,
        "kind": "alert",
        "title": "RELIANCE above 3000",
        "body": "Last price 3001.50",
        "severity": "warning",
        "instrument_id": "NSE:RELIANCE",
        "ref_id": "firing-1",
        "is_sample": False,
        "created_at": clock.now(),
    }
    return Notification(**(values | changes))


def test_the_guard_stops_a_real_connection() -> None:
    with pytest.raises(NetworkUsed), socket.socket() as s:
        s.connect(("127.0.0.1", 9))
    with pytest.raises(NetworkUsed):
        socket.create_connection(("127.0.0.1", 9))
