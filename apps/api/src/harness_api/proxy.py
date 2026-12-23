"""Who is really calling when the web container passes a request on.

The API's port is open on the host too, so a forwarded address counts only when the request came
from the web container itself. Its address is looked up by name, because it changes on a restart.
"""

from __future__ import annotations

import asyncio
import socket

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

_LOOK_EVERY = 10.0  # as nginx does for the API's address


class TrustedProxy:
    def __init__(self, app: ASGIApp, *, host: str) -> None:
        self.app = app
        self._host = host
        self._addresses: frozenset[str] = frozenset()
        self._looked = float("-inf")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        app = self.app
        if (
            scope["type"] in ("http", "websocket")
            and "x-forwarded-for" in Headers(scope=scope)
            and scope.get("client")
            and scope["client"][0] in await self._trusted()
        ):
            # uvicorn's types are its own, for the same ASGI app.
            app = ProxyHeadersMiddleware(app, trusted_hosts=[scope["client"][0]])  # type: ignore[arg-type,assignment]
        await app(scope, receive, send)

    async def _trusted(self) -> frozenset[str]:
        """Nobody while the name can't be found: another container may have the old address now."""
        loop = asyncio.get_running_loop()
        if loop.time() - self._looked > _LOOK_EVERY:
            try:
                async with asyncio.timeout(2):
                    found = await loop.getaddrinfo(self._host, None, type=socket.SOCK_STREAM)
                self._addresses = frozenset(str(entry[4][0]) for entry in found)
            except (OSError, TimeoutError):
                self._addresses = frozenset()
            self._looked = loop.time()
        return self._addresses
