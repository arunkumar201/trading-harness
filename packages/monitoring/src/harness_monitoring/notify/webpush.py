"""Browser push. The encryption and the subscriptions belong to an injected sender.

Push payloads must be encrypted and signed (RFC 8291 and 8292). That needs a reviewed crypto
library, which this package doesn't have, so without a sender the channel stays off and says why.
"""

from __future__ import annotations

import json
from typing import Protocol

from .base import ChannelError, Notification, Severity
from .settings import WebPushSettings, redact

PAYLOAD_LIMIT = 3_900
"""Bytes. Push services accept 4096 after encryption, which adds about 100."""

_TIME_TO_LIVE_SECONDS = 3_600


class WebPushSender(Protocol):
    async def send(self, payload: bytes, *, severity: Severity, ttl_seconds: int) -> None:
        """Encrypt and push to every subscribed browser, or raise ``ChannelError``.

        Drop expired subscriptions here. Never put a subscription's address in an error.
        """
        ...


class WebPushChannel:
    def __init__(self, settings: WebPushSettings, sender: WebPushSender | None = None) -> None:
        self._settings = settings
        self._sender = sender

    @property
    def name(self) -> str:
        return "webpush"

    @property
    def enabled(self) -> bool:
        return self.disabled_reason is None

    @property
    def disabled_reason(self) -> str | None:
        reason = self._settings.disabled_reason()
        if reason is None and self._sender is None:
            return "no web push sender is installed"
        return reason

    async def send(self, notification: Notification) -> None:
        if self._sender is None or not self.enabled:
            raise ChannelError(f"web push is off: {self.disabled_reason}", retryable=False)
        try:
            await self._sender.send(
                build_payload(notification),
                severity=notification.severity,
                ttl_seconds=_TIME_TO_LIVE_SECONDS,
            )
        except ChannelError as exc:
            exc.args = (redact(str(exc), self._settings.vapid_private_key),)
            raise


def build_payload(notification: Notification) -> bytes:
    """JSON for the service worker, with the body cut until it fits."""
    body = notification.body
    while True:
        payload = json.dumps(
            {
                "id": notification.notification_id,
                "kind": notification.kind,
                "severity": notification.severity,
                "title": notification.title,
                "body": body,
                "instrument_id": notification.instrument_id,
                "ref_id": notification.ref_id,
                "is_sample": notification.is_sample,
                "created_at": notification.created_at.isoformat(),
            },
            ensure_ascii=False,
        ).encode()
        if len(payload) <= PAYLOAD_LIMIT:
            return payload
        if not body:
            raise ChannelError("the message is too long for web push", retryable=False)
        body = body[: len(body) * 3 // 4].rstrip("…") + "…" if len(body) > 8 else ""
