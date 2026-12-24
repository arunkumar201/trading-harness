"""Where the alerts of an organisation go besides the inbox: an e-mail address, a webhook, a
Telegram chat.

An admin sets them. What was given is kept encrypted and never shown again, only which address, host
or chat it is. E-mail leaves through the mail server of the settings (``HARNESS_NOTIFY_EMAIL_*``),
and an address counts only once the code that was mailed to it came back, so nobody can have alerts
sent to a stranger. Nobody can name a mail server: that would let a customer reach into our network.

The address of a webhook may not lead into a private network. ``WebhookChannel`` looks at each
address behind the name on every send and connects to that one, so a name that changes later is
refused too.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

import structlog
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from harness_monitoring.clock import SystemClock
from harness_monitoring.notify.base import Channel, ChannelError, Notification
from harness_monitoring.notify.email import EmailChannel
from harness_monitoring.notify.settings import (
    SIGNING_KEY_PREFIX,
    EmailSettings,
    NotifySettings,
    TelegramSettings,
    WebhookSettings,
)
from harness_monitoring.notify.telegram import TelegramChannel
from harness_monitoring.notify.webhook import WebhookChannel
from pydantic import SecretStr, ValidationError
from sqlalchemy import delete, insert, select, update

from harness_api.audit import Audit
from harness_api.db import AlertTargetRow, Sessions
from harness_api.http import ApiError
from harness_api.tenancy import current_organisation

log = structlog.get_logger("harness_api.alerts")

TargetName = Literal["email", "webhook", "telegram"]
NAMES: tuple[TargetName, ...] = ("email", "webhook", "telegram")
_BOT_TOKEN = re.compile(r"\d{3,20}:[A-Za-z0-9_-]{20,100}")
_CHAT_ID = re.compile(r"-?\d{1,20}|@[A-Za-z0-9_]{4,64}")


class Vault:
    """Encrypts the settings of a target, bound to its organisation and channel."""

    def __init__(
        self,
        key: SecretStr | None,
        purpose: str = "alert-targets",
        setting: str = "ALERT_TARGETS_SECRET",
    ) -> None:
        self._setting = setting
        self._cipher = (
            AESGCM(
                hashlib.sha256(f"{purpose}:".encode() + key.get_secret_value().encode()).digest()
            )
            if key is not None
            else None
        )

    @property
    def ready(self) -> bool:
        return self._cipher is not None

    def require(self) -> None:
        """Say so before anything is started that could not be kept."""
        if self._cipher is None:
            raise ApiError(
                409,
                "conflict",
                "This server has no key to keep secrets with. Whoever runs it has to set "
                f"{self._setting} first.",
            )

    def close(self, values: dict[str, str], channel: str) -> str:
        self.require()
        assert self._cipher is not None  # noqa: S101 - narrows the type for mypy
        nonce = os.urandom(12)
        sealed = self._cipher.encrypt(nonce, json.dumps(values).encode(), _bound_to(channel))
        return "v1:" + base64.b64encode(nonce + sealed).decode()

    def open(self, sealed: str, channel: str) -> dict[str, str] | None:
        """None when it was closed with another key, which can't be undone."""
        try:
            if self._cipher is None:
                raise InvalidTag
            raw = base64.b64decode(sealed.removeprefix("v1:"))
            values: dict[str, str] = json.loads(
                self._cipher.decrypt(raw[:12], raw[12:], _bound_to(channel))
            )
        except (InvalidTag, binascii.Error, ValueError):
            log.error("sealed_value_key_wrong", setting=self._setting, channel=channel)
            return None
        return values


def _bound_to(channel: str) -> bytes:
    return f"{current_organisation()}:{channel}".encode()


class SwitchedChannel:
    """A channel whose settings can change while the alerts run. The dispatcher keeps this one."""

    def __init__(self, name: str, inner: Channel | None = None) -> None:
        """Without ``inner`` it isn't known yet what is set, and messages wait."""
        self._name = name
        self.inner = inner

    @property
    def name(self) -> str:
        return self._name

    @property
    def enabled(self) -> bool:
        return self.inner is None or self.inner.enabled

    async def send(self, notification: Notification) -> None:
        if self.inner is None:
            raise ChannelError("where it goes was not read yet")
        await self.inner.send(notification)


@dataclass(frozen=True, slots=True)
class Target:
    channel: TargetName
    enabled: bool
    shown: str
    confirmed: bool


class AlertTargets:
    """All of it is about the organisation of the caller."""

    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        key: SecretStr | None,
        platform: NotifySettings,
        *,
        make: Callable[[str, Any], Channel] | None = None,
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._vault = Vault(key)
        self._mail = platform.email
        self._make = make or _channel

    # --- what an admin sees -------------------------------------------------------------------

    @property
    def can_mail(self) -> bool:
        """The server has a mail server to send with."""
        mail = self._mail
        needed = (mail.host, mail.username, mail.password, mail.from_address)
        return mail.enabled and None not in needed

    async def view(self) -> dict[str, Any]:
        rows = {row.channel: row for row in await self._rows()}
        return {
            "targets": [
                {
                    "channel": name,
                    "available": self._vault.ready and (name != "email" or self.can_mail),
                    "set": name in rows,
                    "enabled": name in rows and rows[name].enabled,
                    "confirmed": name in rows and rows[name].code_hash is None,
                    "shown": rows[name].shown if name in rows else None,
                }
                for name in NAMES
            ]
        }

    # --- changing one -------------------------------------------------------------------------

    async def set_email(self, address: str) -> None:
        """Mails a code to it. Alerts go there once the code came back."""
        self._need_mail()
        code = secrets.token_hex(5).upper()
        values = {"to_address": address}
        self._settings("email", values)  # refuses an address that can't be one
        await self._save("email", values, shown=address, code=code)
        await self._deliver(
            "email",
            values,
            "Confirm this address for alerts",
            "Somebody asked for the alerts of their trading research account to come here. If that "
            f"was you, type this code in the app: {code}\n\n"
            "If not, do nothing. No alert will come.",
        )

    async def confirm_email(self, code: str) -> None:
        row = await self._row("email")
        given = _hash("".join(code.split()).upper())
        if row.code_hash is None:
            return
        if not hmac.compare_digest(row.code_hash, given):
            raise ApiError(409, "conflict", "That isn't the code of the newest mail.")
        async with self._sessions.begin() as session:
            await self._audit.add(session, "alert_target.confirm", target="email")
            await session.execute(
                update(AlertTargetRow)
                .where(AlertTargetRow.channel == "email", AlertTargetRow.code_hash == given)
                .values(code_hash=None, changed_at=datetime.now(UTC))
            )

    async def set_webhook(self, url: str) -> str:
        """Returns the key that signs each message. This is the only time that it can be read."""
        key = SIGNING_KEY_PREFIX + base64.b64encode(secrets.token_bytes(32)).decode()
        values = {"url": url, "signing_key": key}
        settings = self._settings("webhook", values)
        channel = self._make("webhook", settings)
        if isinstance(channel, WebhookChannel) and (why := await channel.refusal()) is not None:
            raise ApiError(409, "conflict", why)
        await self._save("webhook", values, shown=urlsplit(url).hostname or "")
        return key

    async def set_telegram(self, bot_token: str, chat_id: str) -> None:
        if not _BOT_TOKEN.fullmatch(bot_token) or not _CHAT_ID.fullmatch(chat_id):
            raise ApiError(
                422,
                "invalid_request",
                "That isn't a bot token and a chat id. @BotFather gives the token.",
            )
        await self._save(
            "telegram", {"bot_token": bot_token, "chat_id": chat_id}, shown=f"Chat {chat_id}"
        )

    async def switch(self, channel: TargetName, enabled: bool) -> None:
        await self._row(channel)
        async with self._sessions.begin() as session:
            await self._audit.add(
                session, "alert_target.switch", target=channel, after={"enabled": enabled}
            )
            await session.execute(
                update(AlertTargetRow)
                .where(AlertTargetRow.channel == channel)
                .values(enabled=enabled, changed_at=datetime.now(UTC))
            )

    async def remove(self, channel: TargetName) -> None:
        await self._row(channel)
        async with self._sessions.begin() as session:
            await self._audit.add(session, "alert_target.remove", target=channel)
            await session.execute(delete(AlertTargetRow).where(AlertTargetRow.channel == channel))

    async def test(self, channel: TargetName) -> None:
        """Send a message now. Raises with the reason when it did not arrive."""
        row = await self._row(channel)
        if row.code_hash is not None:
            raise ApiError(409, "conflict", "Confirm the address first.")
        values = self._vault.open(row.sealed, channel)
        if values is None:
            raise ApiError(409, "conflict", "A key on the server was changed. Set this one again.")
        await self._deliver(
            channel, values, "Test message", "Alerts of your organisation will come here."
        )

    async def _save(
        self, channel: TargetName, values: dict[str, str], *, shown: str, code: str | None = None
    ) -> None:
        sealed = self._vault.close(values, channel)
        async with self._sessions.begin() as session:
            # The audit row comes first and keeps two of these from running at once.
            await self._audit.add(
                session, "alert_target.set", target=channel, after={"shown": shown}
            )
            await session.execute(delete(AlertTargetRow).where(AlertTargetRow.channel == channel))
            await session.execute(
                insert(AlertTargetRow).values(
                    organisation_id=current_organisation(),
                    channel=channel,
                    enabled=True,
                    shown=shown,
                    sealed=sealed,
                    code_hash=None if code is None else _hash(code),
                    changed_at=datetime.now(UTC),
                )
            )

    async def _deliver(
        self, channel: TargetName, values: dict[str, str], title: str, body: str
    ) -> None:
        message = Notification(
            notification_id=secrets.token_hex(16),
            kind="system",
            title=title,
            body=body,
            severity="info",
            instrument_id=None,
            ref_id=None,
            is_sample=False,
            created_at=datetime.now(UTC),
        )
        try:
            await self._make(channel, self._settings(channel, values)).send(message)
        except ChannelError as error:  # its text never holds a secret or an address
            raise ApiError(409, "conflict", f"It did not arrive: {error}.") from None

    def _need_mail(self) -> None:
        if not self.can_mail:
            raise ApiError(
                409,
                "conflict",
                "This server can't send mail. Whoever runs it has to set HARNESS_NOTIFY_EMAIL_*.",
            )

    # --- for the alerts -----------------------------------------------------------------------

    async def channels(self) -> dict[str, Channel]:
        """Those that are set, confirmed and on. The caller keeps the ones it has if this fails."""
        found: dict[str, Channel] = {}
        for row in await self._rows():
            name: Any = row.channel
            if not row.enabled or row.code_hash is not None:
                continue
            if name == "email" and not self.can_mail:
                continue
            if (values := self._vault.open(row.sealed, name)) is None:
                continue
            found[name] = self._make(name, self._settings(name, values))
        return found

    async def version(self) -> tuple[tuple[str, datetime, bool, bool], ...]:
        """Changes when any of them does."""
        return tuple(
            sorted(
                (row.channel, row.changed_at, row.enabled, row.code_hash is None)
                for row in await self._rows()
            )
        )

    def _settings(self, channel: TargetName, values: dict[str, str]) -> Any:
        try:
            if channel == "email":
                own = self._mail.model_dump() | values | {"enabled": True}
                return EmailSettings.model_validate(own)
            if channel == "webhook":
                return WebhookSettings.model_validate({**values, "enabled": True})
            return TelegramSettings.model_validate({**values, "enabled": True})
        except ValidationError as error:
            why = error.errors(include_input=False, include_url=False, include_context=False)[0]
        # Raised here, not in the handler: pydantic's error keeps the raw values.
        raise ApiError(422, "invalid_request", why["msg"].removeprefix("Value error, "))

    async def _rows(self) -> list[AlertTargetRow]:
        async with self._sessions() as session:
            return list(await session.scalars(select(AlertTargetRow)))

    async def _row(self, channel: TargetName) -> AlertTargetRow:
        async with self._sessions() as session:
            row: AlertTargetRow | None = await session.scalar(
                select(AlertTargetRow).where(AlertTargetRow.channel == channel)
            )
        if row is None:
            raise ApiError(404, "not_found", "That isn't set up.")
        return row


def _channel(name: str, settings: Any) -> Channel:
    if name == "email":
        return EmailChannel(settings)
    if name == "webhook":
        return WebhookChannel(settings, SystemClock())
    return TelegramChannel(settings)


def _hash(code: str) -> str:
    # 40 random bits, asked for by an admin who signed in a moment ago, so a plain hash is enough.
    return hashlib.sha256(code.encode()).hexdigest()
