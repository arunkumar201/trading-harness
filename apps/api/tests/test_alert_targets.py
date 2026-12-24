"""Where the alerts of an organisation go: set by its admin, for it alone, and never readable again."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from api_support import Client, Connect
from harness_api.alert_targets import SwitchedChannel, Vault
from harness_api.context import Caller, acting_as
from harness_api.db import AlertTargetRow
from harness_monitoring.notify.base import ChannelError, Notification
from harness_monitoring.notify.settings import NotifySettings
from pydantic import SecretStr
from sqlalchemy import select
from test_organisations import BETA, two

URL = "/api/v1/alert-targets"
TOKEN = "123456:" + "A" * 35
MAIL = NotifySettings.from_env(
    {
        "HARNESS_NOTIFY_EMAIL_ENABLED": "true",
        "HARNESS_NOTIFY_EMAIL_HOST": "mail.test",
        "HARNESS_NOTIFY_EMAIL_USERNAME": "us",
        "HARNESS_NOTIFY_EMAIL_PASSWORD": "not-a-real-one",  # pragma: allowlist secret
        "HARNESS_NOTIFY_EMAIL_FROM_ADDRESS": "us@mail.test",
    }
)


class Recorder:
    enabled = True

    def __init__(self, name: str, settings: Any, sent: list[Any]) -> None:
        self.name = name
        self.settings = settings
        self._sent = sent

    async def send(self, notification: Notification) -> None:
        self._sent.append((self.name, self.settings, notification))


@asynccontextmanager
async def recorded(connect: Connect) -> AsyncIterator[tuple[Client, Client, list[Any]]]:
    sent: list[Any] = []
    options = {"alert_targets_secret": "k" * 40, "notify": MAIL}
    async with two(connect, **options) as (first, other):
        targets = first.services.alert_targets
        targets._make = lambda name, settings: Recorder(name, settings, sent)
        yield first, other, sent


async def channels_of(client: Client, organisation: str) -> dict[str, bool]:
    every = client.services.alerts_by_organisation
    assert every is not None
    with acting_as(Caller(organisation_id=organisation)):
        return {c.name: c.enabled for c in (await every.ours()).service.channels}


async def test_a_target_is_for_one_organisation_and_hides_its_secret(connect: Connect) -> None:
    async with recorded(connect) as (first, other, sent):
        body = {"bot_token": TOKEN, "chat_id": "-100123"}
        answer = await other.put(f"{URL}/telegram", json=body)
        assert answer.is_success and TOKEN not in answer.text
        shown = {one["channel"]: one for one in answer.json()["targets"]}["telegram"]
        assert (shown["shown"], shown["enabled"], shown["confirmed"]) == (
            "Chat -100123",
            True,
            True,
        )
        assert (await channels_of(first, BETA))["telegram"] is True
        assert (await channels_of(first, "default"))["telegram"] is False
        assert not any(one["set"] for one in (await first.get(URL)).json()["targets"])

        with acting_as(Caller(organisation_id=BETA)):
            async with first.services.sessions() as session:
                row = await session.scalar(select(AlertTargetRow))
        assert row is not None and TOKEN not in row.sealed
        assert TOKEN not in (await other.get("/api/v1/audit")).text

        assert (await other.post(f"{URL}/telegram/test")).status_code == 204
        assert sent[-1][0] == "telegram"
        await other.patch(f"{URL}/telegram", json={"enabled": False})
        assert (await channels_of(first, BETA))["telegram"] is False
        assert (await other.delete(f"{URL}/telegram")).is_success
        assert (await other.delete(f"{URL}/telegram")).status_code == 404


async def test_an_address_counts_once_its_code_came_back(connect: Connect) -> None:
    async with recorded(connect) as (first, other, sent):
        await other.put(f"{URL}/email", json={"address": "desk@beta.test"})
        name, settings, message = sent[-1]
        assert (name, settings.to_address, settings.host) == (
            "email",
            "desk@beta.test",
            "mail.test",
        )
        assert (await channels_of(first, BETA))["email"] is False
        assert (await other.post(f"{URL}/email/test")).status_code == 409
        code = message.body.split("in the app: ")[1].split()[0]
        wrong = await other.post(f"{URL}/email/confirm", json={"code": "0" * 10})
        assert wrong.status_code == 409
        assert (await other.post(f"{URL}/email/confirm", json={"code": code})).is_success
        assert (await channels_of(first, BETA))["email"] is True


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/",
        "https://10.0.0.8/hook",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/",
        "https://[::ffff:10.0.0.8]/",
        "http://example.com/",
        "https://me@example.com/",
    ],
)
async def test_a_webhook_can_not_reach_into_the_network(connect: Connect, url: str) -> None:
    async with two(connect, alert_targets_secret="k" * 40) as (_, other):
        refused = await other.put(f"{URL}/webhook", json={"url": url})
        assert refused.status_code in (409, 422) and url not in refused.text
        assert not any(one["set"] for one in (await other.get(URL)).json()["targets"])


async def test_without_a_key_no_secret_is_kept(client: Client) -> None:
    body = {"bot_token": TOKEN, "chat_id": "5"}
    refused = await client.put(f"{URL}/telegram", json=body)
    assert refused.status_code == 409 and "ALERT_TARGETS_SECRET" in refused.text
    assert not any(one["available"] for one in (await client.get(URL)).json()["targets"])


def test_a_secret_opens_only_for_its_own_organisation() -> None:
    vault = Vault(SecretStr("k" * 40))
    sealed = vault.close({"url": "https://example.com/key"}, "webhook")
    assert vault.open(sealed, "webhook") == {"url": "https://example.com/key"}
    assert vault.open(sealed, "telegram") is None
    assert Vault(SecretStr("other" * 10)).open(sealed, "webhook") is None
    with acting_as(Caller(organisation_id=BETA)):
        assert vault.open(sealed, "webhook") is None


async def test_messages_wait_until_it_is_known_where_they_go() -> None:
    channel = SwitchedChannel("telegram")
    assert channel.enabled
    message = Notification("1", "alert", "T", "B", "info", None, None, False, datetime.now(UTC))
    with pytest.raises(ChannelError) as waiting:
        await channel.send(message)
    assert waiting.value.retryable
