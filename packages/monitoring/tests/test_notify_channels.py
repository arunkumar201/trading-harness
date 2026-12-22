from __future__ import annotations

import asyncio
import io
import json
import smtplib
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage, Message
from typing import Any

import pytest

from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.notify.base import Channel, ChannelError, Severity
from harness_monitoring.notify.dispatcher import RateLimited
from harness_monitoring.notify.email import EmailChannel, build_message, smtp_send
from harness_monitoring.notify.settings import EmailSettings, NotifySettings
from harness_monitoring.notify.telegram import HttpReply, TelegramChannel, urllib_post
from harness_monitoring.notify.webpush import PAYLOAD_LIMIT, WebPushChannel, build_payload
from test_notify_settings import ENV
from test_notify_support import (
    PASSWORD,
    TOKEN,
    VAPID_KEY,
    FakeChannel,
    delivery,
    enqueue,
    make_dispatcher,
    note,
)
from test_notify_support import no_network as no_network

SETTINGS = NotifySettings.from_env(ENV)
OK = HttpReply(200, b'{"ok":true}')


def _telegram(reply: HttpReply | Exception, calls: list[Any] | None = None) -> TelegramChannel:
    def post(url: str, payload: bytes, timeout: float) -> HttpReply:
        if calls is not None:
            calls.append((url, json.loads(payload), timeout))
        if isinstance(reply, Exception):
            raise reply
        return reply

    return TelegramChannel(SETTINGS.telegram, post=post)


def _error(channel: Channel, clock: ManualClock) -> ChannelError:
    with pytest.raises(ChannelError) as caught:
        asyncio.run(channel.send(note(clock)))
    assert caught.value.__context__ is None or "SECRET" not in repr(caught.value.__context__)
    return caught.value


# --- Telegram


def test_telegram_sends_plain_text(clock: ManualClock) -> None:
    calls: list[Any] = []
    asyncio.run(_telegram(OK, calls).send(note(clock, body="<b>*x*</b>")))
    [(url, payload, timeout)] = calls
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert payload["chat_id"] == "42"
    assert payload["text"].endswith("<b>*x*</b>")
    assert "parse_mode" not in payload
    assert timeout > 0


def test_telegram_limit_counts_utf16_units(clock: ManualClock) -> None:
    calls: list[Any] = []
    asyncio.run(_telegram(OK, calls).send(note(clock, body="🚀" * 5_000)))
    text = calls[0][1]["text"]
    assert 4_090 <= len(text.encode("utf-16-le")) // 2 <= 4_096
    assert text.endswith("🚀…")


@pytest.mark.parametrize(
    ("status", "body", "retryable"),
    [
        (400, b'{"ok":false,"description":"Bad Request: chat not found"}', False),
        (401, b"{}", False),
        (403, b"not json", False),
        (500, b"", True),
        (502, b"<html>", True),
        (200, b"<html>a proxy page</html>", True),
        (200, b"[]", True),
    ],
)
def test_telegram_errors(clock: ManualClock, status: int, body: bytes, retryable: bool) -> None:
    error = _error(_telegram(HttpReply(status, body)), clock)
    assert error.retryable is retryable
    assert str(status) in str(error)


@pytest.mark.parametrize(
    ("body", "seconds"),
    [
        (b'{"parameters":{"retry_after":30}}', 30),
        (b'{"parameters":{"retry_after":99999999999999}}', 3600),
        (b'{"parameters":{"retry_after":-5}}', 0),
        (b'{"parameters":[]}', 0),
        (b"", 0),
    ],
)
def test_telegram_rate_limit(clock: ManualClock, body: bytes, seconds: int) -> None:
    error = _error(_telegram(HttpReply(429, body)), clock)
    assert isinstance(error, RateLimited)
    assert error.retryable
    assert error.retry_after == timedelta(seconds=seconds)


@pytest.mark.parametrize(
    "failure",
    [
        urllib.error.URLError(f"https://api.telegram.org/bot{TOKEN}/sendMessage"),
        TimeoutError(TOKEN),
        ValueError(f"bad url {TOKEN}"),
    ],
)
def test_telegram_never_shows_the_token(clock: ManualClock, failure: Exception) -> None:
    error = _error(_telegram(failure), clock)
    assert error.retryable
    assert "SECRET" not in repr(error)

    echo = json.dumps({"description": f"no such bot {TOKEN}"}).encode()
    assert "SECRET" not in str(_error(_telegram(HttpReply(404, echo)), clock))


def test_an_http_error_status_is_a_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: urllib.request.Request, *, timeout: float) -> None:
        assert (request.get_method(), request.data, timeout) == ("POST", b"{}", 3.0)
        raise urllib.error.HTTPError(request.full_url, 429, "", Message(), io.BytesIO(b"slow"))

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    assert urllib_post("https://example.invalid", b"{}", 3.0) == HttpReply(429, b"slow")


# --- e-mail


def _email(failure: Exception | None = None, sent: list[EmailMessage] | None = None) -> Channel:
    def send(message: EmailMessage, settings: EmailSettings, timeout: float) -> None:
        if failure is not None:
            raise failure
        if sent is not None:
            sent.append(message)

    return EmailChannel(SETTINGS.email, send=send)


def test_email_headers_can_not_be_injected(clock: ManualClock) -> None:
    sent: list[EmailMessage] = []
    bad = note(clock, title="Up\r\nBcc: thief@example.com\r\n\r\nhello", body="नमस्ते\n.\nend")
    asyncio.run(_email(sent=sent).send(bad))
    parsed = message_from_bytes(sent[0].as_bytes(), policy=policy.default)
    assert parsed["Bcc"] is None
    assert parsed["Subject"] == "Up Bcc: thief@example.com hello"
    assert parsed["To"] == "me@example.com"
    assert isinstance(parsed, EmailMessage)
    assert "नमस्ते" in parsed.get_content()


def test_email_message_id_is_the_same_on_a_retry(clock: ManualClock) -> None:
    first = build_message(note(clock), SETTINGS.email)
    clock.advance(timedelta(minutes=5))
    again = build_message(note(clock), SETTINGS.email)
    assert first["Message-ID"] == again["Message-ID"] == f"<{'a' * 32}@example.com>"


@pytest.mark.parametrize(
    ("failure", "retryable"),
    [
        (smtplib.SMTPAuthenticationError(535, f"bad {PASSWORD}".encode()), False),
        (smtplib.SMTPAuthenticationError(454, b"try later"), True),
        (smtplib.SMTPRecipientsRefused({"me@example.com": (450, b"busy")}), True),
        (smtplib.SMTPRecipientsRefused({"me@example.com": (550, b"unknown")}), False),
        (smtplib.SMTPServerDisconnected(PASSWORD), True),
        (smtplib.SMTPNotSupportedError("no STARTTLS"), False),
        (ssl.SSLCertVerificationError("bad certificate"), False),
        (ConnectionRefusedError(PASSWORD), True),
        (TimeoutError(), True),
    ],
)
def test_email_errors(clock: ManualClock, failure: Exception, retryable: bool) -> None:
    error = _error(_email(failure), clock)
    assert error.retryable is retryable
    assert "SECRET" not in repr(error)
    assert "me@example.com" not in repr(error)


class FakeSmtp:
    log: list[str]

    def __init__(self, host: str, port: int, *, timeout: float, context: Any = None) -> None:
        self.log.append(f"{type(self).__name__} {host}:{port}")
        self._check(context)

    def _check(self, context: Any) -> None:
        if context is not None:
            assert context.check_hostname
            assert context.verify_mode == ssl.CERT_REQUIRED

    def __enter__(self) -> FakeSmtp:
        return self

    def __exit__(self, *_: object) -> None:
        self.log.append("quit")

    def starttls(self, *, context: Any) -> None:
        self._check(context)
        self.log.append("starttls")

    def login(self, user: str, password: str) -> None:
        assert password == PASSWORD
        self.log.append("login")

    def send_message(self, _: EmailMessage) -> None:
        self.log.append("send")


@pytest.mark.parametrize(
    ("security", "steps"),
    [
        ("starttls", ["Plain smtp.example.com:587", "starttls", "login", "send", "quit"]),
        ("tls", ["Tls smtp.example.com:587", "login", "send", "quit"]),
    ],
)
def test_email_encrypts_before_it_logs_in(
    clock: ManualClock, monkeypatch: pytest.MonkeyPatch, security: str, steps: list[str]
) -> None:
    log: list[str] = []
    monkeypatch.setattr(smtplib, "SMTP", type("Plain", (FakeSmtp,), {"log": log}))
    monkeypatch.setattr(smtplib, "SMTP_SSL", type("Tls", (FakeSmtp,), {"log": log}))
    settings = SETTINGS.email.model_copy(update={"security": security})
    smtp_send(build_message(note(clock), settings), settings, 1.0)
    assert log == steps


# --- web push


class FakeSender:
    def __init__(self, error: Exception | None = None) -> None:
        self.payloads: list[bytes] = []
        self.error = error

    async def send(self, payload: bytes, *, severity: Severity, ttl_seconds: int) -> None:
        if self.error is not None:
            raise self.error
        self.payloads.append(payload)


def test_web_push_needs_a_sender(clock: ManualClock) -> None:
    channel = WebPushChannel(SETTINGS.webpush)
    assert not channel.enabled
    assert channel.disabled_reason == "no web push sender is installed"
    assert not _error(channel, clock).retryable


def test_web_push_hands_over_json(clock: ManualClock) -> None:
    sender = FakeSender()
    asyncio.run(WebPushChannel(SETTINGS.webpush, sender).send(note(clock)))
    assert json.loads(sender.payloads[0])["title"] == "RELIANCE above 3000"


@pytest.mark.parametrize("body", ["🚀" * 2_000, '"' * 2_000, "क" * 2_000, ""])
def test_web_push_payload_fits(clock: ManualClock, body: str) -> None:
    payload = build_payload(note(clock, title="🚀" * 200, body=body))
    assert len(payload) <= PAYLOAD_LIMIT
    json.loads(payload)


def test_web_push_hides_the_key_and_the_endpoint(clock: ManualClock) -> None:
    sender = FakeSender(ChannelError(f"{VAPID_KEY} https://push.example/SECRET", retryable=False))
    error = _error(WebPushChannel(SETTINGS.webpush, sender), clock)
    assert "SECRET" not in repr(error)
    assert not error.retryable


# --- all of them


@pytest.mark.parametrize(
    "make",
    [
        lambda s: TelegramChannel(s.telegram, post=lambda *_: OK),
        lambda s: EmailChannel(s.email, send=lambda *_: None),
        lambda s: WebPushChannel(s.webpush, FakeSender()),
    ],
)
def test_channels_are_off_until_switched_on_and_complete(
    clock: ManualClock, make: Callable[[NotifySettings], Any]
) -> None:
    keys_only = {k: v for k, v in ENV.items() if not k.endswith("_ENABLED")}
    switch_only = {k: v for k, v in ENV.items() if k.endswith("_ENABLED")}
    assert make(SETTINGS).enabled
    for env in ({}, keys_only, switch_only):
        channel = make(NotifySettings.from_env(env))
        assert not channel.enabled
        assert channel.disabled_reason
        assert not _error(channel, clock).retryable
    assert "SECRET" not in repr(make(SETTINGS))


def test_no_secret_reaches_the_database_or_the_log(
    db: Database, clock: ManualClock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    leaky = [
        _telegram(HttpReply(404, json.dumps({"description": f"bot{TOKEN}"}).encode())),
        _email(smtplib.SMTPAuthenticationError(535, PASSWORD.encode())),
        WebPushChannel(SETTINGS.webpush, FakeSender(RuntimeError(VAPID_KEY))),
    ]

    async def unexpected(_: object) -> None:
        raise RuntimeError(TOKEN)

    nid = enqueue(db, clock, "telegram", "email", "webpush", "fake")
    dispatcher = make_dispatcher(db, clock, *leaky, FakeChannel(behave=unexpected))
    asyncio.run(dispatcher.run_once())

    assert delivery(db, nid, "telegram")["status"] == "dead"
    assert delivery(db, nid)["last_error"] == "unexpected RuntimeError"
    saved = [
        str(tuple(row))
        for table in ("deliveries", "audit_log")
        for row in db.all(f"SELECT * FROM {table}")  # noqa: S608
    ]
    assert caplog.text
    assert "SECRET" not in "".join(saved) + caplog.text


def test_a_blocked_service_does_not_hold_up_the_event_loop(clock: ManualClock) -> None:
    release = threading.Event()

    def stuck(*_: object) -> HttpReply:
        release.wait(5)
        return OK

    async def scenario() -> float:
        channel = TelegramChannel(SETTINGS.telegram, post=stuck)
        # More stuck sends than the default thread pool could take on a small machine.
        sends = [asyncio.create_task(channel.send(note(clock))) for _ in range(50)]
        await asyncio.sleep(0.05)
        started = time.perf_counter()
        await asyncio.to_thread(lambda: None)
        took = time.perf_counter() - started
        release.set()
        await asyncio.gather(*sends)
        return took

    assert asyncio.run(scenario()) < 1
