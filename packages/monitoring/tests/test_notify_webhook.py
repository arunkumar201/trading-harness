"""The webhook channel, against a real HTTP server on this computer.

The channel refuses this computer's own address, so ``to_local`` stands in for the last step: it
gets the public address that the channel chose and connects to the test server instead.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import multiprocessing
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from alert_support import STOCK
from harness_monitoring.calendar import SessionCalendar
from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.notify.base import ChannelError
from harness_monitoring.notify.dispatcher import RateLimited
from harness_monitoring.notify.inapp import InAppChannel
from harness_monitoring.notify.settings import NotifySettings, WebhookSettings
from harness_monitoring.notify.webhook import Connect, Streams, WebhookChannel
from harness_monitoring.service import MonitoringService
from harness_monitoring.tools import MonitoringTools
from harness_monitoring.types import Quote
from test_forecast_outcomes import FakeHistory
from test_notify_settings import ENV
from test_notify_support import SIGNING_KEY, delivery, enqueue, make_dispatcher, note

SETTINGS = NotifySettings.from_env(ENV).webhook
PUBLIC = "93.184.215.14"


class Receiver:
    """Records every request. ``answer`` runs before the reply and gives its status and headers."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, Message, bytes]] = []
        self.answer: Callable[[], tuple[int, dict[str, str]]] = lambda: (204, {})
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                receiver.requests.append((self.path, self.headers, body))
                status, headers = receiver.answer()
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port: int = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()


@pytest.fixture
def receiver() -> Iterator[Receiver]:
    running = Receiver()
    yield running
    running.server.shutdown()
    running.server.server_close()


def to_local(port: int, seen: list[tuple[str, int, str]] | None = None) -> Connect:
    async def connect(address: str, wanted_port: int, host: str) -> Streams:
        if seen is not None:
            seen.append((address, wanted_port, host))
        return await asyncio.open_connection("127.0.0.1", port)

    return connect


def channel_to(
    port: int,
    clock: ManualClock,
    *addresses: str,
    seen: list[tuple[str, int, str]] | None = None,
    timeout: float = 5.0,
) -> WebhookChannel:
    return WebhookChannel(
        SETTINGS,
        clock,
        resolve=lambda host, port: list(addresses or (PUBLIC,)),
        connect=to_local(port, seen),
        timeout=timeout,
    )


def error_of(channel: WebhookChannel, clock: ManualClock) -> ChannelError:
    with pytest.raises(ChannelError) as caught:
        asyncio.run(channel.send(note(clock)))
    assert "SECRET" not in repr(caught.value) + repr(caught.value.__context__)
    return caught.value


def test_the_receiver_can_check_who_sent_it(receiver: Receiver, clock: ManualClock) -> None:
    seen: list[tuple[str, int, str]] = []
    body = '<b>*x*</b> <script>alert(1)</script> "नमस्ते"'
    asyncio.run(channel_to(receiver.port, clock, seen=seen).send(note(clock, body=body)))

    assert seen == [(PUBLIC, 8443, "hooks.example.com")]
    [(path, headers, sent)] = receiver.requests
    assert path == "/in/SECRET-path?a=1"
    assert headers["Host"] == "hooks.example.com:8443"
    assert headers["Content-Type"] == "application/json"
    assert json.loads(sent) == {
        "id": "a" * 32,
        "kind": "alert",
        "severity": "warning",
        "title": "RELIANCE above 3000",
        "body": body,
        "instrument_id": "NSE:RELIANCE",
        "ref_id": "firing-1",
        "is_sample": False,
        "created_at": "2026-12-22T04:30:00+00:00",
    }

    # The check from https://www.standardwebhooks.com, done by hand.
    assert headers["webhook-id"] == "a" * 32
    assert headers["webhook-timestamp"] == str(int(clock.now().timestamp()))
    key = base64.b64decode(SIGNING_KEY.removeprefix("whsec_"))
    signed = f"{headers['webhook-id']}.{headers['webhook-timestamp']}.".encode() + sent
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    assert headers["webhook-signature"] == f"v1,{expected}"


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "0.0.0.0",  # noqa: S104 - an address to refuse
        "10.0.0.5",
        "172.16.0.1",
        "192.168.1.1",
        "100.64.0.1",  # shared by an internet provider's customers
        "169.254.169.254",  # where cloud machines keep their keys
        "224.0.0.1",
        "255.255.255.255",
        "::",
        "::1",
        "fc00::1",
        "fe80::1",
        "fe80::1%1",
        "fec0::1",
        "ff02::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.5",
        "::127.0.0.1",
        "64:ff9b::7f00:1",  # these three carry an IPv4 address inside
        "2002:7f00:1::1",
        "2001:0:7f00:1::1",
        "2001:db8::1",
    ],
)
def test_a_private_address_is_refused(receiver: Receiver, clock: ManualClock, address: str) -> None:
    seen: list[tuple[str, int, str]] = []
    # One private address among public ones is enough: it is not left to chance which one is used.
    error = error_of(channel_to(receiver.port, clock, PUBLIC, address, seen=seen), clock)
    assert not error.retryable
    assert "private" in str(error)
    assert seen == []
    assert receiver.requests == []


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "[::1]", "[::ffff:127.0.0.1]", "2130706433", "0x7f.1"]
)
def test_a_private_address_in_the_url_itself_is_refused(clock: ManualClock, host: str) -> None:
    """With the real resolver, which also reads the odd ways to write an address."""
    settings = WebhookSettings.model_validate(
        {"enabled": True, "url": f"https://{host}/", "signing_key": SIGNING_KEY}
    )
    channel = WebhookChannel(settings, clock, connect=to_local(9))
    error = error_of(channel, clock)
    assert not error.retryable
    assert "private" in str(error)


def test_the_name_is_looked_up_once_for_each_send(receiver: Receiver, clock: ManualClock) -> None:
    """A name that turns private after the check must not be asked again for the connection."""
    answers = iter([["2606:2800:21f:cb07::1"], ["127.0.0.1"]])
    seen: list[tuple[str, int, str]] = []
    channel = WebhookChannel(
        SETTINGS,
        clock,
        resolve=lambda host, port: next(answers),
        connect=to_local(receiver.port, seen),
    )
    asyncio.run(channel.send(note(clock)))
    assert [address for address, _, _ in seen] == ["2606:2800:21f:cb07::1"]
    assert not error_of(channel, clock).retryable


def test_the_real_connection_is_encrypted_and_checked(
    monkeypatch: pytest.MonkeyPatch, clock: ManualClock
) -> None:
    opened: list[tuple[str, int, str, ssl.SSLContext]] = []

    async def refuse(address: str, port: int, *, ssl: ssl.SSLContext, server_hostname: str) -> None:
        opened.append((address, port, server_hostname, ssl))
        raise ConnectionRefusedError("SECRET")

    monkeypatch.setattr(asyncio, "open_connection", refuse)
    channel = WebhookChannel(SETTINGS, clock, resolve=lambda host, port: [PUBLIC, "8.8.8.8"])
    assert error_of(channel, clock).retryable
    assert [o[:3] for o in opened] == [  # the second address is tried when the first one fails
        (PUBLIC, 8443, "hooks.example.com"),
        ("8.8.8.8", 8443, "hooks.example.com"),
    ]
    assert opened[0][3].verify_mode is ssl.CERT_REQUIRED
    assert opened[0][3].check_hostname


@pytest.mark.parametrize(
    ("status", "retryable"),
    [(301, False), (307, False), (400, False), (404, False), (408, True), (503, True)],
)
def test_error_answers(
    receiver: Receiver, clock: ManualClock, status: int, retryable: bool
) -> None:
    receiver.answer = lambda: (status, {"Location": "http://127.0.0.1/SECRET"})
    error = error_of(channel_to(receiver.port, clock), clock)
    assert error.retryable is retryable
    assert str(status) in str(error)
    assert len(receiver.requests) == 1  # a redirect is not followed


@pytest.mark.parametrize(
    ("value", "seconds"),
    [("30", 30), ("99999999999999", 3600), ("Wed, 21 Oct 2026 07:28:00 GMT", 0), (None, 0)],
)
def test_a_rate_limit(
    receiver: Receiver, clock: ManualClock, value: str | None, seconds: int
) -> None:
    receiver.answer = lambda: (429, {} if value is None else {"Retry-After": value})
    error = error_of(channel_to(receiver.port, clock), clock)
    assert isinstance(error, RateLimited)
    assert error.retry_after == timedelta(seconds=seconds)


@pytest.mark.parametrize(
    "reply", [b"", b"SSH-2.0-x\r\n\r\n", b"HTTP/1.1 200 OK\r\n", b"x" * 99_999]
)
def test_an_answer_that_is_not_http_is_no_delivery(clock: ManualClock, reply: bytes) -> None:
    async def scenario() -> None:
        async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await reader.readuntil(b"}")
            writer.write(reply)
            writer.close()

        async with await asyncio.start_server(answer, "127.0.0.1", 0) as server:
            await channel_to(server.sockets[0].getsockname()[1], clock).send(note(clock))

    with pytest.raises(ChannelError) as caught:
        asyncio.run(scenario())
    assert caught.value.retryable


def test_a_slow_drip_does_not_stretch_the_time_limit(clock: ManualClock) -> None:
    async def scenario() -> None:
        async def drip(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            while not writer.is_closing():
                writer.write(b"H")
                await asyncio.sleep(0.02)

        async with await asyncio.start_server(drip, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            await channel_to(port, clock, timeout=0.2).send(note(clock))

    started = time.perf_counter()
    with pytest.raises(ChannelError, match=r"no answer within 0\.2 s") as caught:
        asyncio.run(scenario())
    assert caught.value.retryable
    assert time.perf_counter() - started < 2


def test_the_time_limit_is_five_seconds_and_covers_the_name_lookup(
    monkeypatch: pytest.MonkeyPatch, clock: ManualClock
) -> None:
    limits: list[float | None] = []
    real = asyncio.timeout

    def spy(delay: float | None) -> asyncio.Timeout:
        limits.append(delay)
        return real(0.05)

    monkeypatch.setattr(asyncio, "timeout", spy)
    release = threading.Event()

    def hang(host: str, port: int) -> list[str]:
        release.wait(10)
        return [PUBLIC]

    try:
        assert error_of(WebhookChannel(SETTINGS, clock, resolve=hang), clock).retryable
    finally:
        release.set()
    assert limits == [5.0]


@pytest.mark.parametrize(
    ("failure", "retryable"),
    [
        (socket.gaierror("SECRET"), True),
        (UnicodeError("SECRET label too long"), False),
    ],
)
def test_a_name_that_can_not_be_looked_up(
    clock: ManualClock, failure: Exception, retryable: bool
) -> None:
    def resolve(host: str, port: int) -> list[str]:
        raise failure

    assert error_of(WebhookChannel(SETTINGS, clock, resolve=resolve), clock).retryable is retryable


def test_a_bad_certificate_is_not_tried_again(clock: ManualClock) -> None:
    async def connect(address: str, port: int, host: str) -> Streams:
        raise ssl.SSLCertVerificationError("SECRET")

    channel = WebhookChannel(SETTINGS, clock, resolve=lambda host, port: [PUBLIC], connect=connect)
    assert not error_of(channel, clock).retryable


def test_without_settings_it_is_off_and_sends_nothing(db: Database, clock: ManualClock) -> None:
    channel = WebhookChannel(WebhookSettings(), clock)
    assert not channel.enabled
    assert not error_of(channel, clock).retryable
    nid = enqueue(db, clock, "webhook")
    assert asyncio.run(make_dispatcher(db, clock, channel).run_once()) == 0
    assert delivery(db, nid, "webhook")["status"] == "skipped"


def test_a_refused_webhook_is_reported_and_the_inbox_still_gets_the_alert(
    receiver: Receiver, db: Database, clock: ManualClock
) -> None:
    nid = enqueue(db, clock, "webhook", "in_app")
    inbox = InAppChannel(db, clock)
    channel = channel_to(receiver.port, clock, "10.0.0.5")
    asyncio.run(make_dispatcher(db, clock, channel, inbox).run_once())
    row = delivery(db, nid, "webhook")
    assert (row["status"], row["attempts"]) == ("dead", 1)
    assert "private" in row["last_error"]
    assert len(inbox.list()) == 1


def _send_in_own_process(path: Path, now: datetime, port: int) -> None:
    clock = ManualClock(now)
    channel = channel_to(port, clock)
    asyncio.run(make_dispatcher(Database(path), clock, channel).run_once())


def test_a_crash_causes_at_most_one_repeat_with_the_same_id(
    receiver: Receiver, db: Database, db_path: Path, clock: ManualClock
) -> None:
    """The process is killed when the message has arrived but is not yet saved as sent."""
    nid = enqueue(db, clock, "webhook")
    process = multiprocessing.get_context("spawn").Process(
        target=_send_in_own_process, args=(db_path, clock.now(), receiver.port)
    )

    dead = threading.Event()

    def kill_the_sender() -> tuple[int, dict[str, str]]:
        process.kill()
        dead.wait(30)  # no answer before it is gone; only one thread may wait for a process
        return 204, {}

    receiver.answer = kill_the_sender
    process.start()
    process.join(30)
    dead.set()
    assert process.exitcode is not None and process.exitcode < 0
    assert delivery(db, nid, "webhook")["status"] == "sending"

    receiver.answer = lambda: (204, {})
    for _ in range(5):  # five restarts, the first while the old claim still holds
        restarted = make_dispatcher(db, clock, channel_to(receiver.port, clock))
        asyncio.run(restarted.run_once())
        clock.advance(timedelta(minutes=2))
    assert [headers["webhook-id"] for _, headers, _ in receiver.requests] == [nid, nid]
    assert receiver.requests[0][2] == receiver.requests[1][2]
    assert delivery(db, nid, "webhook")["status"] == "sent"


def test_a_price_reaches_the_webhook_after_an_outage_and_a_restart(
    receiver: Receiver, db_path: Path, calendar: SessionCalendar, clock: ManualClock
) -> None:
    """The whole path: a rule, a price that crosses it, and a signed post to the receiver."""

    def start() -> MonitoringService:
        channel = channel_to(receiver.port, clock)
        return MonitoringService(db_path, calendar, FakeHistory(), clock=clock, channels=[channel])

    service = start()
    rule = {
        "name": "Breakout",
        "instrument_id": STOCK,
        "trigger": {"kind": "price_level", "side": "above", "level": "1500.50"},
        "channels": ["webhook"],
    }
    MonitoringTools(service).call("create_alert", rule, actor="chat")
    service.tick()
    now = clock.now()
    receiver.answer = lambda: (503, {})
    for _ in range(2):  # the second price must not send a second alert
        service.on_quote(
            Quote(
                instrument_id=STOCK,
                price=Decimal("1500.50"),
                source="test",
                exchange_ts=now,
                received_ts=now,
            )
        )
    asyncio.run(service._dispatcher.run_once())
    service.close()

    service = start()
    receiver.answer = lambda: (204, {})
    for _ in range(3):
        clock.advance(timedelta(minutes=1))
        asyncio.run(service._dispatcher.run_once())
    service.close()

    (_, first, body), (_, second, again) = receiver.requests  # refused once, then taken
    assert first["webhook-id"] == second["webhook-id"] and body == again
    assert json.loads(body)["title"] == "RELIANCE is at ₹1,500.50, at or above ₹1,500.50"
    key = base64.b64decode(SIGNING_KEY.removeprefix("whsec_"))
    signed = f"{second['webhook-id']}.{second['webhook-timestamp']}.".encode() + again
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    assert second["webhook-signature"] == f"v1,{expected}"
