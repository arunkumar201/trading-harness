"""Webhooks: signed, tried again, logged, for one organisation, and never into a private network."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from api_support import Client, Connect, until
from harness_api.context import Caller, acting_as
from harness_api.db import WebhookDeliveryRow, WebhookEndpointRow
from harness_api.notify.sender import _AT_ONCE, _EACH, WAITS
from harness_api.notify.webhooks import EVENTS, KEEP, MOST, Outgoing, _delivery
from harness_monitoring.clock import SystemClock
from harness_monitoring.notify.webhook import SignedPost, Streams
from sqlalchemy import func, insert, select, update
from test_organisations import BETA, two

URL = "/api/v1/webhooks"
PUBLIC = "93.184.215.14"
STOPPED = "trading_state.changed.v1"
OPTIONS: dict[str, Any] = {"alert_targets_secret": "k" * 40}


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
def database_url(request: pytest.FixtureRequest, tmp_path: Path) -> str:
    """On PostgreSQL with the login of the app, for which row security counts."""
    if request.param == "postgres":
        return str(request.getfixturevalue("postgres_as_app"))
    return f"sqlite+aiosqlite:///{tmp_path / 'data' / 'test.db'}"


class Receiver:
    """A real HTTP server on this computer. ``to`` leads every public address to it."""

    def __init__(self) -> None:
        self.got: list[tuple[str, dict[str, str], bytes]] = []
        self.status = 204
        self.more = ""
        self.hang: set[str] = set()
        self.address = [PUBLIC]
        self.port = 0

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode().split("\r\n")
        headers = dict(line.lower().split(": ", 1) for line in head[1:] if line)
        raw = dict(line.split(": ", 1) for line in head[1:] if line)
        body = await reader.readexactly(int(headers["content-length"]))
        self.got.append((head[0].split()[1], raw, body))
        if headers["host"] in self.hang:
            await asyncio.sleep(30)
        writer.write(f"HTTP/1.1 {self.status} x\r\n{self.more}\r\n".encode())
        writer.close()

    async def to(self, address: str, port: int, host: str) -> Streams:
        assert (address, port) == (PUBLIC, 443)
        return await asyncio.open_connection("127.0.0.1", self.port)


@pytest.fixture
async def receiver() -> AsyncIterator[Receiver]:
    one = Receiver()
    server = await asyncio.start_server(one.handle, "127.0.0.1", 0)
    one.port = server.sockets[0].getsockname()[1]
    yield one
    server.close()


def lead(client: Client, receiver: Receiver, timeout: float = 1) -> None:
    """In place of the internet. The sender in the background uses it too."""
    post = SignedPost(
        SystemClock(), resolve=lambda *_: receiver.address, connect=receiver.to, timeout=timeout
    )
    client.services.webhooks._post = post
    client.services.webhook_sender._post = post
    client.services.limits._message = 1000


@asynccontextmanager
async def ready(connect: Connect, receiver: Receiver) -> AsyncIterator[Client]:
    async with connect(**OPTIONS) as client:
        lead(client, receiver)
        yield client


async def add(client: Client, *events: str, host: str = "hooks.test") -> dict[str, Any]:
    body = {"url": f"https://{host}/in/SECRET?a=1", "events": events or [STOPPED], "name": "Desk"}
    answer = await client.post(URL, json=body)
    assert answer.status_code == 201, answer.text
    made: dict[str, Any] = answer.json()
    return made


async def happen(client: Client, state: str = "HALTED") -> None:
    body = {"state": state, "reason": "a reason"}
    assert (await client.post("/api/v1/paper/trading-state", json=body)).is_success
    await client.services.fan_out.look()


async def settle(client: Client) -> None:
    await client.services.webhook_sender.send_all()


async def log_of(client: Client, webhook_id: str) -> list[dict[str, Any]]:
    answer = await client.get(f"{URL}/{webhook_id}/deliveries")
    found: list[dict[str, Any]] = answer.json()["deliveries"]
    return found


async def make_due(client: Client) -> None:
    async with client.services.sessions.begin() as session:
        due = datetime.now(UTC) - timedelta(seconds=1)
        await session.execute(
            update(WebhookDeliveryRow)
            .where(WebhookDeliveryRow.status == "waiting")
            .values(next_at=due)
        )


def signed(key: str, headers: dict[str, str], body: bytes) -> str:
    """The check of https://www.standardwebhooks.com, done by hand."""
    text = f"{headers['webhook-id']}.{headers['webhook-timestamp']}.".encode() + body
    secret = base64.b64decode(key.removeprefix("whsec_"))
    return "v1," + base64.b64encode(hmac.new(secret, text, hashlib.sha256).digest()).decode()


async def test_an_event_arrives_signed_and_is_in_the_log(
    connect: Connect, receiver: Receiver
) -> None:
    async with ready(connect, receiver) as client:
        made = await add(client)
        await happen(client)
        await settle(client)
        ((path, headers, body),) = receiver.got
        assert path == "/in/SECRET?a=1"
        assert headers["webhook-signature"] == signed(made["signing_key"], headers, body)
        sent = json.loads(body)
        assert (sent["id"], sent["type"], sent["is_sample"]) == (
            headers["webhook-id"],
            STOPPED,
            True,
        )
        assert sent["data"] == {"reason": "a reason", "before": "ACTIVE", "after": "HALTED"}

        (entry,) = await log_of(client, made["id"])
        assert (entry["status"], entry["attempts"], entry["body"]) == ("delivered", 1, sent)
        assert [one["status"] for one in entry["tries"]] == [204]
        seen = (await client.get(URL)).text + (await client.get("/api/v1/audit")).text
        assert "SECRET" not in seen and made["signing_key"] not in seen
        async with client.services.sessions() as session:
            sealed = await session.scalar(select(WebhookEndpointRow.sealed))
        assert sealed is not None and "SECRET" not in sealed

        await client.services.fan_out.look()
        await settle(client)
        assert len(receiver.got) == 1


async def test_only_what_was_asked_for_is_sent(connect: Connect, receiver: Receiver) -> None:
    async with ready(connect, receiver) as client:
        made = await add(client, "order.filled.v1")
        await happen(client)
        assert await log_of(client, made["id"]) == []
        await client.patch(f"{URL}/{made['id']}", json={"events": [STOPPED]})
        await happen(client, "ACTIVE")
        assert len(await log_of(client, made["id"])) == 1
        bad = await client.post(URL, json={"url": "https://x.test/", "events": ["order.made-up"]})
        assert bad.status_code in (400, 422)


async def test_it_is_tried_again_with_the_same_id_until_it_arrives(
    connect: Connect, receiver: Receiver
) -> None:
    async with ready(connect, receiver) as client:
        made = await add(client)
        receiver.status = 500
        await happen(client)
        await settle(client)
        (entry,) = await log_of(client, made["id"])
        wait = datetime.fromisoformat(entry["next_at"]) - datetime.now(UTC)
        assert timedelta(seconds=5) < wait <= WAITS[0] * 1.2
        assert (entry["status"], entry["error"]) == ("waiting", "The receiver answered 500.")
        (one,) = (await client.get(URL)).json()["webhooks"]
        assert one["failing_since"] is not None
        await settle(client)
        assert len(receiver.got) == 1  # it isn't due yet

        receiver.status, receiver.more = 429, "Retry-After: 900\r\n"
        await make_due(client)
        await settle(client)
        (entry,) = await log_of(client, made["id"])
        wait = datetime.fromisoformat(entry["next_at"]) - datetime.now(UTC)
        assert wait > timedelta(minutes=14)

        receiver.status = 200
        await make_due(client)
        await settle(client)
        (entry,) = await log_of(client, made["id"])
        assert (entry["status"], entry["error"]) == ("delivered", None)
        assert [one["status"] for one in entry["tries"]] == [500, 429, 200]
        assert len({headers["webhook-id"] for _, headers, _ in receiver.got}) == 1
        assert len({body for *_, body in receiver.got}) == 1
        (one,) = (await client.get(URL)).json()["webhooks"]
        assert one["failing_since"] is None


async def test_one_that_lets_nothing_through_for_a_day_is_switched_off_and_told(
    connect: Connect, receiver: Receiver
) -> None:
    async with ready(connect, receiver) as client:
        made = await add(client)
        receiver.status = 503
        await happen(client)
        for _ in range(len(WAITS)):
            await settle(client)
            await make_due(client)
        async with client.services.sessions.begin() as session:
            await session.execute(
                update(WebhookEndpointRow).values(failing_since=datetime.now(UTC) - sum_of_waits())
            )
        await happen(client, "ACTIVE")
        await make_due(client)
        await settle(client)
        (one,) = (await client.get(URL)).json()["webhooks"]
        assert (one["enabled"], one["stopped"]) == (
            False,
            "Nothing arrived there for most of a day.",
        )
        entries = await log_of(client, made["id"])
        assert {entry["status"] for entry in entries} == {"failed"}
        assert max(entry["attempts"] for entry in entries) == len(WAITS) + 1
        page = (await client.get("/api/v1/notifications")).json()["notifications"]
        assert page[0]["title"] == "The webhook to hooks.test was switched off"

        count = len(receiver.got)
        await happen(client)
        await settle(client)
        assert len(receiver.got) == count
        again = f"{URL}/{made['id']}/deliveries/{entries[0]['id']}/again"
        assert (await client.post(again)).status_code == 409
        receiver.status = 200
        await client.patch(f"{URL}/{made['id']}", json={"enabled": True})
        assert (await client.post(again)).status_code == 202
        await settle(client)
        assert (await log_of(client, made["id"]))[0]["status"] == "delivered"


def sum_of_waits() -> timedelta:
    return sum(WAITS, timedelta(0))


async def test_gone_and_redirects_are_not_tried_again(connect: Connect, receiver: Receiver) -> None:
    async with ready(connect, receiver) as client:
        made = await add(client)
        receiver.status, receiver.more = 302, "Location: http://127.0.0.1/\r\n"
        await happen(client)
        await settle(client)
        assert (await log_of(client, made["id"]))[0]["status"] == "failed"
        receiver.status, receiver.more = 410, ""
        await happen(client, "ACTIVE")
        await settle(client)
        assert len(receiver.got) == 2
        (one,) = (await client.get(URL)).json()["webhooks"]
        assert one["enabled"] is False and "410" in one["stopped"]


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.8", "169.254.169.254", "::1"])
async def test_a_private_address_is_refused_now_and_later(
    connect: Connect, receiver: Receiver, address: str
) -> None:
    async with ready(connect, receiver) as client:
        made = await add(client)
        receiver.address = [PUBLIC, address]
        refused = await client.post(URL, json={"url": "https://in.test/", "events": [STOPPED]})
        assert refused.status_code == 409 and "private" in refused.text
        await happen(client)  # the name of the first one leads there too by now
        await settle(client)
        (entry,) = await log_of(client, made["id"])
        assert entry["status"] == "failed" and "private" in entry["error"]
        assert receiver.got == []


@pytest.mark.parametrize("url", ["http://hooks.test/", "https://me:pw@hooks.test/", "ftp://x/"])
async def test_an_address_that_is_not_plain_https_is_refused(
    connect: Connect, receiver: Receiver, url: str
) -> None:
    async with ready(connect, receiver) as client:
        answer = await client.post(URL, json={"url": url, "events": [STOPPED]})
        assert answer.status_code == 422 and url not in answer.text


async def test_a_key_can_be_changed_or_ended(connect: Connect, receiver: Receiver) -> None:
    async with ready(connect, receiver) as client:
        made = await add(client)
        path = f"{URL}/{made['id']}/key"
        second = (await client.post(path, json={})).json()["signing_key"]
        await happen(client)
        await settle(client)
        _, headers, body = receiver.got[-1]
        both = [signed(key, headers, body) for key in (second, made["signing_key"])]
        assert headers["webhook-signature"].split() == both

        third = (await client.post(path, json={"end_old_now": True})).json()["signing_key"]
        await happen(client, "ACTIVE")
        await settle(client)
        _, headers, body = receiver.got[-1]
        assert headers["webhook-signature"].split() == [signed(third, headers, body)]


async def test_a_test_message_and_removing(connect: Connect, receiver: Receiver) -> None:
    async with ready(connect, receiver) as client:
        made = await add(client)
        queued = await client.post(f"{URL}/{made['id']}/test")
        assert queued.status_code == 202
        await settle(client)
        assert json.loads(receiver.got[0][2])["type"] == "webhook.test.v1"
        (entry,) = await log_of(client, made["id"])
        assert entry["id"] == queued.json()["delivery_id"]
        assert (await client.delete(f"{URL}/{made['id']}")).json()["webhooks"] == []
        assert (await client.get(f"{URL}/{made['id']}/deliveries")).status_code == 404
        async with client.services.sessions() as session:
            left = select(func.count()).select_from(WebhookDeliveryRow)
            assert await session.scalar(left) == 0


async def test_another_organisation_gets_and_sees_nothing(
    connect: Connect, receiver: Receiver
) -> None:
    async with two(connect, **OPTIONS) as (first, other):
        lead(first, receiver)
        mine = await add(first, host="first.test")
        theirs = await add(other, host="other.test")
        await happen(other)
        await settle(first)
        assert [headers["Host"] for _, headers, _ in receiver.got] == ["other.test"]
        assert [one["id"] for one in (await first.get(URL)).json()["webhooks"]] == [mine["id"]]
        assert (await first.get(f"{URL}/{theirs['id']}/deliveries")).status_code == 404
        assert (await first.delete(f"{URL}/{theirs['id']}")).status_code == 404
        with acting_as(Caller(organisation_id=BETA)):
            async with first.services.sessions() as session:
                count = select(func.count()).select_from(WebhookDeliveryRow)
                assert await session.scalar(count) == 1


async def test_one_that_hangs_does_not_hold_up_the_others(
    connect: Connect, receiver: Receiver
) -> None:
    async with ready(connect, receiver) as client:
        lead(client, receiver, timeout=20)
        services = client.services
        slow = await add(client, host="slow.test")
        quick = await add(client, host="quick.test")
        receiver.hang = {"slow.test"}
        now = datetime.now(UTC)
        events = [
            Outgoing(f"e{number}", STOPPED, now, {}, is_sample=True) for number in range(_AT_ONCE)
        ]
        async with services.sessions.begin() as session:
            await services.webhooks.queue(session, events)
        async with asyncio.timeout(10):  # less than one try of the slow one takes
            while [h["Host"] for _, h, _ in receiver.got].count("quick.test") < _AT_ONCE:
                await services.webhook_sender.start_due()
                await asyncio.sleep(0.005)
        hanging = [headers for _, headers, _ in receiver.got if headers["Host"] == "slow.test"]
        assert len(hanging) == _EACH
        assert slow["id"] != quick["id"]


async def test_one_queued_while_it_was_switched_off_is_not_sent(
    connect: Connect, receiver: Receiver
) -> None:
    async with ready(connect, receiver) as client:
        made = await add(client)
        await client.patch(f"{URL}/{made['id']}", json={"enabled": False})
        async with client.services.sessions.begin() as session:
            now = datetime.now(UTC)
            late = _delivery(made["id"], "late", STOPPED, now, {}, sample=True)
            await session.execute(insert(WebhookDeliveryRow).values(late))
        await settle(client)
        assert receiver.got == []
        (entry,) = await log_of(client, made["id"])
        assert (entry["status"], entry["error"]) == ("failed", "The webhook was switched off.")


async def test_tries_are_limited_apart_from_the_alert_targets(
    connect: Connect, receiver: Receiver
) -> None:
    async with ready(connect, receiver) as client:
        client.services.limits._message = 2
        made = await add(client)
        assert (await client.post("/api/v1/alert-targets/webhook/test")).status_code == 404
        path = f"{URL}/{made['id']}/test"
        assert (await client.post(path)).status_code == 202
        assert (await client.post(path)).status_code == 429


async def test_a_changed_order_is_told(connect: Connect, receiver: Receiver) -> None:
    async with ready(connect, receiver) as client:
        await add(client, "order.modified.v1")
        order = {
            "symbol": "ZELQORA",
            "side": "BUY",
            "quantity": 2,
            "order_type": "LIMIT",
            "price": 100,
        }
        placed = await client.post("/api/v1/paper/orders", json=order)
        assert placed.is_success, placed.text
        order_id = placed.json()["id"]
        changed = await client.patch(f"/api/v1/paper/orders/{order_id}", json={"quantity": 1})
        assert changed.is_success, changed.text
        await client.services.fan_out.look()
        await settle(client)
        ((_, _, body),) = receiver.got
        data = json.loads(body)["data"]
        assert (data["order_id"], data["quantity"]) == (order_id, 1)


async def test_the_background_sender_sends_by_itself(connect: Connect, receiver: Receiver) -> None:
    async with ready(connect, receiver) as client:
        await add(client)
        body = {"state": "HALTED", "reason": "x"}
        await client.post("/api/v1/paper/trading-state", json=body)

        async def arrived() -> bool:
            return bool(receiver.got)

        await until(arrived)


async def test_there_is_a_limit_and_the_log_ends(connect: Connect, receiver: Receiver) -> None:
    async with ready(connect, receiver) as client:
        for number in range(MOST):
            made = await add(client, host=f"h{number}.test")
        body = {"url": "https://more.test/", "events": [STOPPED]}
        assert (await client.post(URL, json=body)).status_code == 409
        await client.post(f"{URL}/{made['id']}/test")
        await settle(client)
        old = datetime.now(UTC) - KEEP * 1.1
        async with client.services.sessions.begin() as session:
            await session.execute(update(WebhookDeliveryRow).values(finished_at=old))
        await client.services.webhooks.prune()
        assert await log_of(client, made["id"]) == []


async def test_without_a_key_on_the_server_nothing_can_be_set(client: Client) -> None:
    view = (await client.get(URL)).json()
    assert view["available"] is False
    assert {one["type"] for one in view["events"]} == set(EVENTS)
    body = {"url": "https://hooks.test/", "events": [STOPPED]}
    assert (await client.post(URL, json=body)).status_code == 409
