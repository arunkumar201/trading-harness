"""A small MCP client: JSON-RPC over HTTP POST, with JSON or event-stream replies."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Callable
from typing import Any

import httpx
import orjson

PROTOCOL_VERSION = "2025-06-18"
MAX_REPLY_BYTES = 4 * 1024 * 1024
_SESSION_HEADER = "Mcp-Session-Id"


class UpstreamError(Exception):
    """WorldMonitor could not answer. The message is ours and safe to show."""


class CircuitOpen(UpstreamError):
    """Recent calls failed, so this one was not tried."""


class CircuitBreaker:
    """Stops calling a dead service for a while, then lets one call through to test it."""

    def __init__(
        self,
        failures: int = 3,
        cooldown: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = failures
        self._cooldown = cooldown
        self._clock = clock
        self._failures = 0
        self._open_until = 0.0
        self._probing = False

    @property
    def is_open(self) -> bool:
        return self._failures >= self._limit and self._clock() < self._open_until

    def before_call(self) -> None:
        if self._failures < self._limit:
            return
        if self._clock() < self._open_until or self._probing:
            raise CircuitOpen("WorldMonitor is not answering. Trying again shortly.")
        self._probing = True

    def succeeded(self) -> None:
        self._failures = 0
        self._probing = False

    def failed(self) -> None:
        self._failures += 1
        self._probing = False
        if self._failures >= self._limit:
            self._open_until = self._clock() + self._cooldown

    def abandoned(self) -> None:
        """The call was cancelled, which says nothing about the service."""
        self._probing = False


class McpClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        *,
        timeout: float = 8.0,
        retries: int = 1,
        backoff: float = 0.2,
        breaker: CircuitBreaker | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "User-Agent": "trading-harness/0.1",
        }
        if api_key:
            headers["X-WorldMonitor-Key"] = api_key
        self._url = f"{base_url}/api/mcp"
        self._http = httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(timeout, connect=min(2.0, timeout)),
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
            follow_redirects=False,  # a redirect would carry the key to another host
            transport=transport,
        )
        self._timeout = timeout
        self._retries = retries
        self._backoff = backoff
        self.breaker = breaker or CircuitBreaker()
        self._session: str | None = None
        self._next_id = 0

    async def close(self) -> None:
        await self._http.aclose()

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Run one tool and return its JSON payload."""
        self.breaker.before_call()
        try:
            async with asyncio.timeout(self._timeout):
                payload = await self._call_tool(name, arguments)
        except UpstreamError:
            self.breaker.failed()
            raise
        except TimeoutError:
            self.breaker.failed()
            raise UpstreamError("WorldMonitor took too long to answer.") from None
        except BaseException:
            self.breaker.abandoned()
            raise
        self.breaker.succeeded()
        return payload

    async def _call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        params = {"name": name, "arguments": arguments}
        status, reply = await self._request("tools/call", params)
        if status in (400, 404):
            # WorldMonitor answers without a handshake, but the MCP standard allows a server to
            # insist on one (400) or to forget a session (404).
            await self._handshake()
            status, reply = await self._request("tools/call", params)
        return _payload(status, reply)

    async def _handshake(self) -> None:
        self._session = None
        status, reply = await self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "trading-harness", "version": "0.1.0"},
            },
        )
        if status != 200 or "result" not in reply:
            raise UpstreamError(_refusal(status))
        await self._request("notifications/initialized", None, notify=True)

    async def _request(
        self, method: str, params: dict[str, Any] | None, *, notify: bool = False
    ) -> tuple[int, dict[str, Any]]:
        self._next_id += 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notify:
            message["id"] = self._next_id
        body = orjson.dumps(message)
        for attempt in range(self._retries + 1):
            try:
                return await self._post(body, None if notify else self._next_id)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError):
                if attempt == self._retries:
                    raise UpstreamError("WorldMonitor can't be reached.") from None
                # Jitter only spreads retries out, so it needs no secure randomness.
                await asyncio.sleep(self._backoff * 2**attempt * random.uniform(0.5, 1.5))  # noqa: S311
            except httpx.TimeoutException:
                raise UpstreamError("WorldMonitor took too long to answer.") from None
            except httpx.HTTPError:
                raise UpstreamError("WorldMonitor closed the connection early.") from None
        raise AssertionError("unreachable")

    async def _post(self, body: bytes, request_id: int | None) -> tuple[int, dict[str, Any]]:
        headers = {"MCP-Protocol-Version": PROTOCOL_VERSION} if self._session else {}
        if self._session:
            headers[_SESSION_HEADER] = self._session
        async with self._http.stream("POST", self._url, content=body, headers=headers) as response:
            self._session = response.headers.get(_SESSION_HEADER, self._session)
            if request_id is None:
                return response.status_code, {}
            if response.headers.get("content-type", "").startswith("text/event-stream"):
                return response.status_code, await _read_event_stream(response, request_id)
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data += chunk
                if len(data) > MAX_REPLY_BYTES:
                    raise UpstreamError("WorldMonitor sent a reply that is too large.")
        return response.status_code, _parse(bytes(data))


async def _read_event_stream(response: httpx.Response, request_id: int) -> dict[str, Any]:
    """Stop at the reply to our request: a server may keep the stream open after it."""
    data: list[str] = []
    size = 0
    async for line in response.aiter_lines():
        size += len(line)
        if size > MAX_REPLY_BYTES:
            raise UpstreamError("WorldMonitor sent a reply that is too large.")
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        elif not line and data:
            message = _parse("\n".join(data).encode())
            data = []
            if message.get("id") == request_id:
                return message
    return _parse("\n".join(data).encode()) if data else {}


def _parse(raw: bytes) -> dict[str, Any]:
    try:
        value = orjson.loads(raw)
    except orjson.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _refusal(status: int) -> str:
    if status in (401, 403):
        return "WorldMonitor refused the key. Check WORLDMONITOR_API_KEY."
    if status == 429:
        return "WorldMonitor's request limit is used up for now."
    return "WorldMonitor could not answer the request."


def _payload(status: int, reply: dict[str, Any]) -> dict[str, Any]:
    result = reply.get("result")
    error = reply.get("error")
    if isinstance(error, dict) and error.get("code") == -32029:
        raise UpstreamError(_refusal(429))
    if status != 200 or not isinstance(result, dict) or result.get("isError"):
        raise UpstreamError(_refusal(status))
    payload = result.get("structuredContent")
    if not isinstance(payload, dict):
        content = result.get("content")
        first = content[0] if isinstance(content, list) and content else {}
        text = first.get("text") if isinstance(first, dict) else None
        payload = _parse(text.encode()) if isinstance(text, str) else {}
    if not payload or payload.get("_budget_exceeded"):
        raise UpstreamError("WorldMonitor sent a reply this app can't read.")
    return payload
