"""Webhook: posts each alert as signed JSON to an address of the person's choice.

The signature follows https://www.standardwebhooks.com, so receivers can check it with a ready-made
library. ``webhook-id`` stays the same on a repeat, so a receiver can drop the second copy.

The address may not lead into a private network. The name is looked up once, every address behind
it is checked, and the connection goes to a checked address, so a name that changes in between
can't get around the check. Redirects are refused for the same reason.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import re
import socket
import ssl
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import urlsplit

from ..clock import Clock
from .base import ChannelError, Notification
from .dispatcher import RateLimited
from .outbox import as_fields
from .settings import SIGNING_KEY_PREFIX, WebhookSettings

Streams = tuple[asyncio.StreamReader, asyncio.StreamWriter]
Resolve = Callable[[str, int], list[str]]
"""Every address behind a host name. Runs in a thread."""
Connect = Callable[[str, int, str], Awaitable[Streams]]
"""Open an encrypted connection to an address and port, for the host name on its certificate."""

_WORKERS = 4
_STATUS = re.compile(rb"HTTP/1\.[01] (\d{3})[ \r]")
_RETRY_AFTER = re.compile(rb"\r\nretry-after:[ \t]*(\d+)[ \t]*\r\n", re.IGNORECASE)
_PUBLIC_IPV6 = ipaddress.IPv6Network("2000::/3")


def system_resolve(host: str, port: int) -> list[str]:
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(sockaddr[0]) for *_, sockaddr in found))


async def tls_connect(address: str, port: int, host: str) -> Streams:
    context = ssl.create_default_context()
    return await asyncio.open_connection(address, port, ssl=context, server_hostname=host)


class WebhookChannel:
    def __init__(
        self,
        settings: WebhookSettings,
        clock: Clock,
        *,
        resolve: Resolve = system_resolve,
        connect: Connect = tls_connect,
        timeout: float = 5.0,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._resolve = resolve
        self._connect = connect
        self._timeout = timeout
        # Its own threads, so that a stuck name lookup can't use up the ones other code shares.
        self._pool = ThreadPoolExecutor(_WORKERS, thread_name_prefix="notify-webhook")

    @property
    def name(self) -> str:
        return "webhook"

    @property
    def enabled(self) -> bool:
        return self.disabled_reason is None

    @property
    def disabled_reason(self) -> str | None:
        return self._settings.disabled_reason()

    async def refusal(self) -> str | None:
        """Why nothing could be sent to this address, before it is saved. It sends nothing. The
        same check runs at every send, because what is behind a name can change."""
        url = self._settings.url
        parts = urlsplit(url.get_secret_value() if url is not None else "")
        try:
            async with asyncio.timeout(self._timeout):
                await self._addresses(parts.hostname or "", parts.port or 443)
        except ChannelError as error:
            return f"{str(error)[0].upper()}{str(error)[1:]}."
        except (OSError, TimeoutError, ValueError):
            return "There is nothing at that address."
        return None

    async def send(self, notification: Notification) -> None:
        url, key = self._settings.url, self._settings.signing_key
        if url is None or key is None or not self.enabled:
            raise ChannelError(f"the webhook is off: {self.disabled_reason}", retryable=False)
        failure: ChannelError | None = None
        try:
            # One limit for the whole send, name lookup included.
            async with asyncio.timeout(self._timeout):
                head = await self._post(
                    url.get_secret_value(), key.get_secret_value(), notification
                )
        except TimeoutError:
            failure = ChannelError(f"the webhook gave no answer within {self._timeout:g} s")
        except (OSError, EOFError, asyncio.LimitOverrunError, ValueError) as exc:
            # Only the type: the text of these errors can hold the address, and so a key.
            # A bad certificate or a name that can't exist means a wrong setting.
            failure = ChannelError(
                f"could not reach the webhook ({type(exc).__name__})",
                retryable=not isinstance(exc, ValueError),
            )
        if failure is not None:  # raised here so that it doesn't carry the original error
            raise failure
        _check(head)

    async def _post(self, url: str, signing_key: str, notification: Notification) -> bytes:
        """Send the request and return the head of the answer. The rest is never read."""
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port or 443
        body = json.dumps(as_fields(notification)).encode()
        message_id = notification.notification_id
        timestamp = str(int(self._clock.now().timestamp()))
        head = (
            f"POST {parts.path or '/'}{'?' if parts.query else ''}{parts.query} HTTP/1.1",
            f"Host: {parts.netloc}",
            "User-Agent: trading-harness",
            "Content-Type: application/json",
            f"Content-Length: {len(body)}",
            f"webhook-id: {message_id}",
            f"webhook-timestamp: {timestamp}",
            f"webhook-signature: {_sign(signing_key, message_id, timestamp, body)}",
            "Connection: close",
            "\r\n",
        )
        reader, writer = await self._open(host, port)
        try:
            writer.write("\r\n".join(head).encode("ascii") + body)
            answer = b"HTTP/1.1 100 "
            while answer.startswith((b"HTTP/1.1 1", b"HTTP/1.0 1")):  # "wait", not yet an answer
                answer = await reader.readuntil(b"\r\n\r\n")
            return answer
        finally:
            writer.transport.abort()

    async def _addresses(self, host: str, port: int) -> list[str]:
        """Those behind the name. Raises when one of them is not on the public internet."""
        loop = asyncio.get_running_loop()
        addresses = await loop.run_in_executor(self._pool, self._resolve, host, port)
        if not addresses or not all(map(_is_public, addresses)):
            raise ChannelError(
                "refused: the webhook address leads into a private network", retryable=False
            )
        return addresses

    async def _open(self, host: str, port: int) -> Streams:
        addresses = await self._addresses(host, port)
        for address in addresses[:-1]:
            try:
                return await self._connect(address, port, host)
            except OSError:
                continue
        return await self._connect(addresses[-1], port, host)


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        # Outside 2000::/3 are local addresses and the forms that carry an IPv4 address inside.
        # 6to4 (2002::/16) is the one such form within it that some Python versions call global.
        return ip in _PUBLIC_IPV6 and ip.is_global and ip.sixtofour is None
    return ip.is_global and not ip.is_multicast


def _sign(signing_key: str, message_id: str, timestamp: str, body: bytes) -> str:
    key = base64.b64decode(signing_key.removeprefix(SIGNING_KEY_PREFIX))
    signed = f"{message_id}.{timestamp}.".encode() + body
    return "v1," + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()


def _check(head: bytes) -> None:
    found = _STATUS.match(head)
    if found is None:
        raise ChannelError("the webhook's answer was not HTTP")
    status = int(found[1])
    if 200 <= status < 300:
        return
    if status == 429:
        wait = _RETRY_AFTER.search(head)
        seconds = min(int(wait[1][:9]), 3600) if wait else 0
        raise RateLimited("the webhook answered 429", retry_after=timedelta(seconds=seconds))
    if 300 <= status < 400:
        raise ChannelError(
            f"the webhook answered {status}: redirects are not followed", retryable=False
        )
    raise ChannelError(f"the webhook answered {status}", retryable=status >= 500 or status == 408)
