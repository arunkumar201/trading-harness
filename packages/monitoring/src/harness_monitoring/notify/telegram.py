"""Telegram bot messages, sent as plain text so that a quoted headline is never markup."""

from __future__ import annotations

import asyncio
import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import quote

from .base import ChannelError, Notification
from .dispatcher import RateLimited
from .outbox import as_text, one_line
from .settings import TelegramSettings, redact

MESSAGE_LIMIT = 4096
"""Telegram counts UTF-16 units, so most emoji count as two."""

_MAX_REPLY_BYTES = 65_536
_WORKERS = 4


@dataclass(frozen=True, slots=True)
class HttpReply:
    status: int
    body: bytes


HttpPost = Callable[[str, bytes, float], HttpReply]
"""Post JSON to a URL with a timeout in seconds. An HTTP error status is a reply, not a raise."""


def urllib_post(url: str, payload: bytes, timeout: float) -> HttpReply:
    request = urllib.request.Request(  # noqa: S310 - the caller builds a fixed https URL
        url, data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:  # noqa: S310
            return HttpReply(reply.status, reply.read(_MAX_REPLY_BYTES))
    except urllib.error.HTTPError as error:
        with error:
            return HttpReply(error.code, error.read(_MAX_REPLY_BYTES))


class TelegramChannel:
    def __init__(
        self, settings: TelegramSettings, *, post: HttpPost = urllib_post, timeout: float = 10.0
    ) -> None:
        self._settings = settings
        self._post = post
        self._timeout = timeout
        # Its own threads, so that a stuck connection can't use up the ones other code shares.
        self._pool = ThreadPoolExecutor(_WORKERS, thread_name_prefix="notify-telegram")

    @property
    def name(self) -> str:
        return "telegram"

    @property
    def enabled(self) -> bool:
        return self.disabled_reason is None

    @property
    def disabled_reason(self) -> str | None:
        return self._settings.disabled_reason()

    async def send(self, notification: Notification) -> None:
        token = self._settings.bot_token
        if token is None or not self.enabled:
            raise ChannelError(f"Telegram is off: {self.disabled_reason}", retryable=False)
        url = f"https://api.telegram.org/bot{quote(token.get_secret_value(), safe=':')}/sendMessage"
        payload = json.dumps(
            {
                "chat_id": self._settings.chat_id,
                "text": _clip_utf16(as_text(notification), MESSAGE_LIMIT),
                "link_preview_options": {"is_disabled": True},
            }
        ).encode()

        loop = asyncio.get_running_loop()
        failure = ""
        try:
            reply = await loop.run_in_executor(self._pool, self._post, url, payload, self._timeout)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            # Only the type: the text of these errors can hold the URL, and so the token.
            failure = type(exc).__name__
        if failure:
            raise ChannelError(f"could not reach Telegram ({failure})")
        self._check(reply)

    def _check(self, reply: HttpReply) -> None:
        answer = _parse(reply.body)
        if reply.status == 200 and answer.get("ok") is True:
            return
        why = redact(str(answer.get("description", "")), self._settings.bot_token)
        message = one_line(f"Telegram answered {reply.status} {why}", 200)
        if reply.status == 429:
            raise RateLimited(message, retry_after=_retry_after(answer))
        # A 200 without "ok" comes from something in between, such as a proxy's own page.
        raise ChannelError(message, retryable=reply.status >= 500 or reply.status == 200)


def _parse(body: bytes) -> dict[str, Any]:
    try:
        answer = json.loads(body)
    except (ValueError, RecursionError):
        return {}
    return answer if isinstance(answer, dict) else {}


def _retry_after(answer: dict[str, Any]) -> timedelta:
    parameters = answer.get("parameters")
    seconds = parameters.get("retry_after") if isinstance(parameters, dict) else None
    if not isinstance(seconds, int):
        return timedelta(0)
    return timedelta(seconds=min(max(seconds, 0), 3600))


def _clip_utf16(text: str, limit: int) -> str:
    units = text.encode("utf-16-le")
    if len(units) <= limit * 2:
        return text
    return units[: (limit - 1) * 2].decode("utf-16-le", "ignore") + "…"
