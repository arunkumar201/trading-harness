"""What Alertmanager sends reaches the log and every channel, once each."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from harness_api.notifier import Notifier, alerts_route
from harness_monitoring.notify.base import ChannelError, Notification
from starlette.applications import Starlette


class _Channel:
    enabled = True

    def __init__(self, name: str, *failures: ChannelError) -> None:
        self.name = name
        self.failures = list(failures)
        self.got: list[Notification] = []

    async def send(self, notification: Notification) -> None:
        if self.failures:
            raise self.failures.pop(0)
        self.got.append(notification)


def group(status: str = "firing") -> dict[str, Any]:
    return {
        "version": "4",
        "groupKey": '{}:{alertname="CoreDown"}',
        "status": status,
        "alerts": [
            {
                "status": status,
                "labels": {"alertname": "CoreDown", "severity": "critical", "job": "core"},
                "annotations": {
                    "summary": "core is down",
                    "runbook_url": "https://example.com/core-down",
                },
                "fingerprint": "abc",
            }
        ],
    }


async def post(notifier: Notifier, body: Any) -> int:
    app = Starlette(routes=[alerts_route(notifier)])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://notifier"
    ) as client:
        return (await client.post("/alerts", json=body)).status_code


async def test_an_alert_and_its_end_go_to_every_channel() -> None:
    mail, hook = _Channel("email"), _Channel("webhook")
    notifier = Notifier([mail, hook])
    assert await post(notifier, group()) == 200
    assert await post(notifier, group("resolved")) == 200
    for channel in (mail, hook):
        assert [m.title for m in channel.got] == ["Critical: core is down", "Over: core is down"]
        assert [m.severity for m in channel.got] == ["critical", "info"]
        assert "https://example.com/core-down" in channel.got[0].body


async def test_a_failed_channel_is_tried_again_and_the_other_gets_no_second_copy() -> None:
    mail, hook = _Channel("email", ChannelError("away")), _Channel("webhook")
    notifier = Notifier([mail, hook])
    assert await post(notifier, group()) == 503  # Alertmanager then sends it again
    assert await post(notifier, group()) == 200
    assert (len(mail.got), len(hook.got)) == (1, 1)
    assert mail.got[0].notification_id == hook.got[0].notification_id
    assert await post(notifier, group()) == 200  # hours later, because it still lasts
    assert (len(mail.got), len(hook.got)) == (2, 2)


async def test_a_wrong_setting_is_not_tried_again() -> None:
    mail = _Channel("email", ChannelError("wrong password", retryable=False))
    assert await post(Notifier([mail]), group()) == 200
    assert mail.got == []


async def test_with_no_channel_the_alert_is_in_the_log(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert await post(Notifier([]), group()) == 200
    assert "CoreDown" in capsys.readouterr().out


async def test_other_bodies_are_refused() -> None:
    assert await post(Notifier([]), {"status": "firing", "alerts": []}) == 422
