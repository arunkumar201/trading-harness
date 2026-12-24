"""Passes on what Alertmanager sends: into the log always, and to every channel that is switched on.

The channels are the ones of the price alerts, set with ``HARNESS_NOTIFY_*``. This process needs
neither the API nor the database, so it can say that they are down. When a channel fails for now,
the answer is 503 and Alertmanager sends the same group again. A channel that already has the
message is then left out.

Only Alertmanager can reach it, inside the Docker network, so it asks for no password.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections import OrderedDict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Literal

import structlog
from harness_monitoring.notify.base import Channel, ChannelError, Notification, Severity
from harness_monitoring.notify.outbox import BODY_LIMIT, TITLE_LIMIT, clean_text, one_line
from prometheus_client import Counter
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from harness_api.alerts import outside_channels
from harness_api.runtime import Process, run
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.notifier")

SENT = Counter(
    "server_alert_messages_total",
    "Messages about the servers, by channel and how the send ended",
    ["channel", "result"],
)

_MAX_BODY = 1024 * 1024
_KEEP = 200
"""Unfinished messages to remember. Alertmanager sends few groups, so this is never reached."""


class _FromOutside(BaseModel):
    model_config = ConfigDict(extra="ignore")


class ServerAlert(_FromOutside):
    status: Literal["firing", "resolved"]
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    fingerprint: str = ""

    @property
    def name(self) -> str:
        return self.labels.get("alertname", "unnamed")

    @property
    def severity(self) -> Severity:
        return "critical" if self.labels.get("severity") == "critical" else "warning"

    @property
    def summary(self) -> str:
        return self.annotations.get("summary") or self.name


class Group(_FromOutside):
    """The part that is used of https://prometheus.io/docs/alerting/latest/configuration/#webhook_config."""

    group_key: str = Field(default="", alias="groupKey")
    status: Literal["firing", "resolved"]
    alerts: list[ServerAlert] = Field(min_length=1)

    def key(self) -> str:
        """The same when Alertmanager sends the same group again after a failure."""
        parts = sorted(f"{alert.fingerprint}:{alert.status}" for alert in self.alerts)
        return hashlib.sha256("\n".join([self.group_key, *parts]).encode()).hexdigest()

    def message(self) -> Notification:
        firing = [alert for alert in self.alerts if alert.status == "firing"]
        first = (firing or self.alerts)[0]
        more = len(self.alerts) - 1
        title = f"{'Over' if not firing else first.severity.capitalize()}: {first.summary}"
        if more:
            title += f" (and {more} more)"
        lines = []
        for alert in self.alerts:
            lines.append(f"{'Over' if alert.status == 'resolved' else 'Now'}: {alert.summary}")
            if alert.status == "firing" and (page := alert.annotations.get("runbook_url")):
                lines.append(f"What to do: {page}")
        critical = any(alert.severity == "critical" for alert in firing)
        return Notification(
            notification_id=uuid.uuid4().hex,
            kind="system",
            title=one_line(title, TITLE_LIMIT),
            body=clean_text("\n".join(lines), BODY_LIMIT),
            severity="critical" if critical else "warning" if firing else "info",
            instrument_id=None,
            ref_id=first.name,
            is_sample=False,
            created_at=datetime.now(UTC),
        )


class Notifier:
    def __init__(self, channels: Sequence[Channel]) -> None:
        self._channels = [channel for channel in channels if channel.enabled]
        self._unfinished: OrderedDict[str, tuple[Notification, set[str]]] = OrderedDict()
        self._one = asyncio.Lock()
        for channel in self._channels:  # so that the first failure shows as a rise
            for result in ("sent", "failed"):
                SENT.labels(channel.name, result)

    @property
    def names(self) -> list[str]:
        return [channel.name for channel in self._channels]

    async def take(self, group: Group) -> bool:
        """Log the alerts and send one message. False: a channel failed that may work later."""
        async with self._one:
            key = group.key()
            message, done = self._unfinished.get(key) or (group.message(), set())
            if key not in self._unfinished:
                _write(group)
            waiting = [channel for channel in self._channels if channel.name not in done]
            finished = await asyncio.gather(*(self._send(c, message) for c in waiting))
            done |= {c.name for c, ok in zip(waiting, finished, strict=True) if ok}
            self._unfinished.pop(key, None)
            if len(done) == len(self._channels):
                return True
            self._unfinished[key] = (message, done)
            while len(self._unfinished) > _KEEP:
                self._unfinished.popitem(last=False)
            return False

    async def _send(self, channel: Channel, message: Notification) -> bool:
        """True when nothing more can be done: it was sent, or another try would fail the same."""
        try:
            await channel.send(message)
        except ChannelError as error:
            SENT.labels(channel.name, "failed").inc()
            log.error(
                "server_alert_not_sent",
                channel=channel.name,
                detail=str(error),
                again=error.retryable,
            )
            return not error.retryable
        SENT.labels(channel.name, "sent").inc()
        return True


def _write(group: Group) -> None:
    for alert in group.alerts:
        write = log.info if alert.status == "resolved" else log.error
        write(
            "server_alert",
            alert=alert.name,
            status=alert.status,
            severity=alert.severity,
            summary=one_line(alert.summary, TITLE_LIMIT),
            job=alert.labels.get("job"),
        )


def alerts_route(notifier: Notifier) -> Route:
    async def alerts(request: Request) -> Response:
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > _MAX_BODY:
                return JSONResponse({"error": "too large"}, 413)
        try:
            group = Group.model_validate_json(bytes(body))
        except ValidationError:
            log.warning("server_alert_not_readable")
            return JSONResponse({"error": "not a group of alerts"}, 422)
        sent = await notifier.take(group)
        return JSONResponse({"sent": sent}, 200 if sent else 503)

    return Route("/alerts", alerts, methods=["POST"])


async def work(process: Process) -> None:
    process.ready()
    await process.stop.wait()


if __name__ == "__main__":
    settings = Settings()
    notifier = Notifier(outside_channels(settings.notify))
    run("notifier", work, settings, settings.notifier_port, routes=[alerts_route(notifier)])
