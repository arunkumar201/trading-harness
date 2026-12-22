"""E-mail over SMTP. The connection is always encrypted and the server's certificate checked."""

from __future__ import annotations

import asyncio
import smtplib
import ssl
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage

from .base import ChannelError, Notification
from .outbox import TITLE_LIMIT, as_text, one_line
from .settings import EmailSettings

SmtpSend = Callable[[EmailMessage, EmailSettings, float], None]
"""Send one message with a timeout in seconds, or raise what ``smtplib`` would raise."""

_WORKERS = 4


def smtp_send(message: EmailMessage, settings: EmailSettings, timeout: float) -> None:
    if settings.host is None or settings.username is None or settings.password is None:
        raise ValueError("e-mail settings are incomplete")
    context = ssl.create_default_context()
    client: smtplib.SMTP
    if settings.security == "tls":
        client = smtplib.SMTP_SSL(settings.host, settings.port, timeout=timeout, context=context)
    else:
        client = smtplib.SMTP(settings.host, settings.port, timeout=timeout)
    with client:
        if settings.security == "starttls":
            client.starttls(context=context)  # raises if the server doesn't offer it
        client.login(settings.username, settings.password.get_secret_value())
        client.send_message(message)


class EmailChannel:
    def __init__(
        self, settings: EmailSettings, *, send: SmtpSend = smtp_send, timeout: float = 10.0
    ) -> None:
        self._settings = settings
        self._send = send
        self._timeout = timeout
        # Its own threads, so that a stuck connection can't use up the ones other code shares.
        self._pool = ThreadPoolExecutor(_WORKERS, thread_name_prefix="notify-email")

    @property
    def name(self) -> str:
        return "email"

    @property
    def enabled(self) -> bool:
        return self.disabled_reason is None

    @property
    def disabled_reason(self) -> str | None:
        return self._settings.disabled_reason()

    async def send(self, notification: Notification) -> None:
        if not self.enabled:
            raise ChannelError(f"e-mail is off: {self.disabled_reason}", retryable=False)
        loop = asyncio.get_running_loop()
        failure: ChannelError | None = None
        try:
            message = build_message(notification, self._settings)
            await loop.run_in_executor(
                self._pool, self._send, message, self._settings, self._timeout
            )
        except (OSError, smtplib.SMTPException, ValueError) as exc:
            failure = _failure(exc)
        if failure is not None:  # raised here so that it doesn't carry the original error
            raise failure


def build_message(notification: Notification, settings: EmailSettings) -> EmailMessage:
    """The Message-ID stays the same on a retry, so mail apps can hide the second copy."""
    sender = settings.from_address or ""
    message = EmailMessage()
    message["Subject"] = one_line(notification.title, TITLE_LIMIT)
    message["From"] = sender
    message["To"] = settings.to_address or ""
    message["Date"] = notification.created_at
    message["Message-ID"] = f"<{notification.notification_id}@{sender.rpartition('@')[2]}>"
    message["Auto-Submitted"] = "auto-generated"
    message.set_content(as_text(notification))
    return message


def _failure(exc: Exception) -> ChannelError:
    """Describe an error by type and SMTP code only. A server's own words can repeat a login."""
    code: int | None = None
    if isinstance(exc, smtplib.SMTPResponseException):
        code = exc.smtp_code
    elif isinstance(exc, smtplib.SMTPRecipientsRefused):
        code = next((code for code, _ in exc.recipients.values()), None)
    if code is not None:
        return ChannelError(
            f"mail server answered {code} ({type(exc).__name__})", retryable=not 500 <= code < 600
        )
    # These mean a wrong setting, so trying again can't help. Never fall back to plain text.
    permanent = isinstance(
        exc, (smtplib.SMTPNotSupportedError, ssl.SSLCertVerificationError, ValueError)
    )
    return ChannelError(f"could not send e-mail ({type(exc).__name__})", retryable=not permanent)
