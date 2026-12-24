"""E-mail about someone's own login: links, and notices that it was used or changed.

Off until ``SMTP_HOST`` is set. The messages are plain text. A link's secret is in the message and
nowhere else, so nothing here logs an address or a text.
"""

from __future__ import annotations

import asyncio
import smtplib
from collections.abc import Coroutine
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from typing import Any

import structlog
from harness.calendar import IST
from harness_monitoring.notify.email import SmtpSend, smtp_send
from harness_monitoring.notify.outbox import clean_text, one_line
from harness_monitoring.notify.settings import EmailSettings

from harness_api.context import FIRST_ORGANISATION
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.mail")
_SECONDS = 10.0
_FOOTER = "\n\nTrading harness, paper trading only. Nobody reads answers to this address."


class Mail:
    def __init__(
        self,
        settings: Settings,
        send: SmtpSend = smtp_send,
        server: EmailSettings | None = None,
    ) -> None:
        """``server`` is another one than the one of the ``SMTP_`` settings."""
        self._server = server or EmailSettings(
            enabled=settings.smtp_host is not None,
            host=settings.smtp_host,
            port=settings.smtp_port,
            security=settings.smtp_security,
            username=settings.smtp_username,
            password=settings.smtp_password,
            from_address=settings.smtp_from,
        )
        needed = (self._server.host, self._server.username, self._server.password)
        self.on = self._server.enabled and None not in (*needed, self._server.from_address)
        self._home = settings.public_url or ""
        self._send = send
        # Its own threads, so that a mail server that hangs can't use up those of the rest.
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="account-mail")
        self._waiting: set[asyncio.Task[Any]] = set()

    async def send(self, to: str, kind: str, subject: str, text: str, *, most: int = 4000) -> bool:
        """Whether the mail server took it. ``kind`` is for the log."""
        if not self.on:
            return False
        sender = self._server.from_address or ""
        message = EmailMessage()
        try:
            message["Subject"] = one_line(subject, 150)
            message["From"] = sender
            message["To"] = to
            message["Date"] = format_datetime(datetime.now(UTC))
            message["Message-ID"] = make_msgid(domain=sender.rpartition("@")[2])
            message["Auto-Submitted"] = "auto-generated"
            message.set_content(clean_text(text, most) + _FOOTER)
            await asyncio.get_running_loop().run_in_executor(
                self._pool, self._send, message, self._server, _SECONDS
            )
        except (OSError, smtplib.SMTPException, ValueError) as error:
            # By type only: a server's own words can repeat the address or the login.
            log.warning("account_mail_failed", kind=kind, error=type(error).__name__)
            return False
        log.info("account_mail_sent", kind=kind)
        return True

    def later(self, work: Coroutine[Any, Any, object]) -> None:
        """Nobody waits for it, so how long it takes tells nobody anything."""
        task = asyncio.create_task(work)
        self._waiting.add(task)
        task.add_done_callback(self._done)

    def _done(self, task: asyncio.Task[Any]) -> None:
        self._waiting.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            log.error("account_mail_failed", kind="later", error=type(error).__name__)

    async def close(self) -> None:
        if self._waiting:
            await asyncio.wait(self._waiting, timeout=_SECONDS)
        self._pool.shutdown(wait=False, cancel_futures=True)

    # --- what is written ----------------------------------------------------------------------

    def _link(self, secret: str) -> str:
        return f"{self._home}/join#{secret}"

    def _sign_in(self, slug: str) -> str:
        return f"{self._home}/{'sign-in' if slug == FIRST_ORGANISATION else f'o/{slug}'}"

    async def invitation(self, to: str, organisation: str, secret: str, until: datetime) -> bool:
        return await self.send(
            to,
            "invitation",
            f"Join {organisation} on Trading harness",
            f"An admin of {organisation} invites you to Trading harness, where you research and "
            f"paper trade Indian stocks.\n\nOpen this link to choose a name and a password:\n"
            f"{self._link(secret)}\n\nIt works once, until {_when(until)}. Whoever opens it gets "
            "in, so don't pass it on. If you don't know who sent this, do nothing.",
        )

    async def new_password(
        self, to: str, name: str, organisation: str, secret: str, until: datetime
    ) -> bool:
        return await self.send(
            to,
            "new_password",
            "Choose a new password for Trading harness",
            f"Somebody asked for a new password for {name} in {organisation}.\n\nOpen this link "
            f"to choose one:\n{self._link(secret)}\n\nIt works once, until {_when(until)}. If that "
            "wasn't you, do nothing: your password stays as it is.",
        )

    async def signed_in(
        self, to: str, name: str, organisation: str, slug: str, client: str, agent: str
    ) -> bool:
        return await self.send(
            to,
            "signed_in",
            "New sign-in to Trading harness",
            f"{name} of {organisation} signed in at {_when(datetime.now(UTC))}.\n\n"
            f"Address: {client}\nBrowser: {one_line(agent, 200) or 'not known'}\n\n"
            "If that was you, there is nothing to do. If not, change your password and end that "
            f"session under Account, or tell an admin at once:\n{self._sign_in(slug)}",
        )

    async def password_changed(self, to: str, name: str, organisation: str, slug: str) -> bool:
        return await self.send(
            to,
            "password_changed",
            "Your password for Trading harness was changed",
            f"The password of {name} in {organisation} was changed at "
            f"{_when(datetime.now(UTC))}, and every other session was ended.\n\nIf that wasn't "
            f"you, tell an admin at once:\n{self._sign_in(slug)}",
        )

    async def address_changed(self, to: str, name: str, organisation: str) -> bool:
        return await self.send(
            to,
            "address_changed",
            "Your e-mail address for Trading harness was changed",
            f"An admin changed the e-mail address of {name} in {organisation}. Links and notices "
            "no longer come to this one.\n\nIf you didn't expect that, ask an admin.",
        )


def _when(moment: datetime) -> str:
    return f"{moment.astimezone(IST):%d %B %Y, %H:%M} IST"
