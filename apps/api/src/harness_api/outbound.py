"""HTTPS requests to an address that a customer typed in: the public internet only.

Such an address could name a machine beside this server, which its owner can't reach themselves. So
the name is looked up once, every address behind it is checked, and the connection goes to a checked
address. A name that changes in between can't get around that. The certificate is still checked
against the name. Redirects are refused for the same reason, and no proxy from the environment is
used, since it would look the name up itself.
"""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import AsyncIterator, Iterable
from typing import Any
from urllib.parse import urlsplit

import httpcore
import httpx
from harness_monitoring.notify.webhook import is_public, system_resolve

MOST_BYTES = 1024 * 1024
_SECONDS = 5.0
_IN_ALL = 10.0


class Unreachable(Exception):
    """No usable answer. It never says why: that would tell a stranger what is in our network."""


def is_web_address(url: str) -> bool:
    """https on its usual port, with no login in it. Anything a browser or we may be sent to."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    plain = url.isascii() and url.isprintable() and not set(url) & set(' "<>\\^`{|}')
    return (
        plain
        and len(url) <= 500
        and parts.scheme == "https"
        and bool(parts.hostname)
        and "@" not in parts.netloc
        and port in (None, 443)
        and not parts.fragment
    )


class _PublicOnly(httpcore.AsyncNetworkBackend):
    def __init__(self) -> None:
        self._real = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - the signature is httpcore's
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            async with asyncio.timeout(timeout):
                addresses = await asyncio.to_thread(system_resolve, host, port)
        except (OSError, UnicodeError) as error:
            raise httpcore.ConnectError("no such name") from error
        if not addresses or not all(map(is_public, addresses)):
            raise httpcore.ConnectError("not on the public internet")
        failure: Exception = httpcore.ConnectError("no address")
        for address in addresses[:4]:
            try:
                return await self._real.connect_tcp(
                    address, port, timeout, local_address, socket_options
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as error:
                failure = error
        raise failure

    async def connect_unix_socket(self, *_: Any, **__: Any) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("not on the public internet")

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class _Body(httpx.AsyncByteStream):
    def __init__(self, stream: Any) -> None:
        self._stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for part in self._stream:
            yield part

    async def aclose(self) -> None:
        await self._stream.aclose()


class PublicTransport(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl.create_default_context(),
            max_connections=10,
            max_keepalive_connections=0,  # each request looks the name up and checks it again
            network_backend=_PublicOnly(),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        answer = await self._pool.handle_async_request(
            httpcore.Request(
                method=request.method,
                url=str(request.url),
                headers=request.headers.raw,
                content=await request.aread(),
                extensions=request.extensions,
            )
        )
        return httpx.Response(answer.status, headers=answer.headers, stream=_Body(answer.stream))

    async def aclose(self) -> None:
        await self._pool.aclose()


class PublicWeb:
    """``transport`` stands in for the internet in tests. No setting can put one here."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(
            transport=transport or PublicTransport(),
            timeout=_SECONDS,
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": "trading-harness", "Accept": "application/json"},
        )

    async def json(
        self,
        url: str,
        *,
        form: dict[str, str] | None = None,
        login: tuple[str, str] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """GET, or POST with a form. The status, and the JSON object that came with it."""
        if not is_web_address(url):
            raise Unreachable
        auth = httpx.BasicAuth(*login) if login else None
        try:
            async with (
                asyncio.timeout(_IN_ALL),
                self._client.stream(
                    "GET" if form is None else "POST", url, data=form, auth=auth
                ) as answer,
            ):
                body = bytearray()
                async for part in answer.aiter_bytes():
                    body += part
                    if len(body) > MOST_BYTES:
                        raise Unreachable
                found = httpx.Response(200, content=bytes(body)).json()
                status = answer.status_code
        except (httpx.HTTPError, OSError, ValueError, RecursionError) as error:
            raise Unreachable from error
        except (
            httpcore.NetworkError,
            httpcore.TimeoutException,
            httpcore.ProtocolError,
            httpcore.UnsupportedProtocol,
        ) as error:
            raise Unreachable from error
        if not isinstance(found, dict):
            raise Unreachable
        return status, found

    async def close(self) -> None:
        await self._client.aclose()
