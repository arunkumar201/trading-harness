"""Request plumbing: ids, timing, auth, body limits, JSON responses and the error shape."""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from typing import Any

import orjson
import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from harness.tools import ToolError
from harness_market import NoPrices
from opentelemetry.trace import Span, StatusCode
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import HTTPConnection
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocket

from harness_api.context import Caller, set_caller
from harness_api.db import is_database_down
from harness_api.errors import ErrorCode
from harness_api.telemetry import trace_id, traced

log = structlog.get_logger("harness_api.http")

_CODES: dict[int, ErrorCode] = {
    400: "invalid_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "invalid_request",
    422: "invalid_request",
    429: "too_many_requests",
    503: "unavailable",
}
DATABASE_DOWN = (
    "The database can't be reached, so nothing was changed. Paper orders are refused until it is "
    "back. Prices still work."
)
# The API returns JSON only. The web app's own pages bring their own policy (see web.py).
_SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(self), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cache-Control": "no-store",
}
_HSTS = "max-age=31536000"
FILE_UPLOAD = "/api/v1/chat/attachments"
# A null character in a JSON body, unless its backslash is escaped itself and the text is about one.
_NULL_IN_JSON = re.compile(rb"(?<!\\)(?:\\\\)*\\u0000")

Check = Callable[[Scope, Headers], Awaitable[Caller]]


class ApiError(Exception):
    """A failure with a code and a sentence that are both safe to send to the client."""

    def __init__(
        self,
        status: int,
        code: ErrorCode,
        message: str,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.headers = headers or {}
        self.status = status
        self.code = code
        self.message = message


def _default(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    raise TypeError(f"{type(value).__name__} is not JSON serialisable")


def dumps(value: Any) -> bytes:
    return orjson.dumps(value, default=_default, option=orjson.OPT_SERIALIZE_NUMPY)


def json_response(value: Any, status: int = 200) -> Response:
    body = value if isinstance(value, bytes) else dumps(value)
    return Response(body, status_code=status, media_type="application/json")


def error_response(status: int, code: ErrorCode, message: str) -> Response:
    return json_response({"error": {"code": code, "message": message}}, status)


def api_error_response(error: ApiError) -> Response:
    response = error_response(error.status, error.code, error.message)
    response.headers.update(error.headers)
    return response


def _replay(body: bytes, receive: Receive) -> Receive:
    sent = False

    async def replay() -> Message:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return replay


def route_path(scope: Scope) -> str:
    """The path the router matches: without the prefix a proxy or ``--root-path`` adds."""
    return str(scope["path"]).removeprefix(str(scope.get("root_path", "")))


def _has_null(scope: Scope, body: bytes) -> bool:
    """PostgreSQL can't store a null character, so no path, query or text may bring one in."""
    return route_path(scope).startswith("/api/") and (
        "\x00" in scope["path"]
        or b"%00" in scope.get("query_string", b"")
        or (
            route_path(scope) != FILE_UPLOAD  # a file's bytes, not JSON
            and b"\\u0000" in body
            and _NULL_IN_JSON.search(body) is not None
        )
    )


class RequestMiddleware:
    """One pure ASGI layer, so the per-request cost stays in microseconds."""

    def __init__(
        self, app: ASGIApp, *, check: Check, max_body_bytes: int, max_file_bytes: int
    ) -> None:
        self.app = app
        self._check = check
        self._max_body = max_body_bytes
        self._max_file = max_file_bytes

    async def _refusal(self, scope: Scope, headers: Headers) -> Response | None:
        who = Caller("anonymous", trace_id=trace_id())
        checked = route_path(scope).startswith("/api/")
        if checked:
            try:
                who = replace(await self._check(scope, headers), trace_id=trace_id())
            except ApiError as error:
                return api_error_response(error)
            except SQLAlchemyError as error:
                if not is_database_down(error):
                    raise
                return error_response(503, "unavailable", DATABASE_DOWN)
        set_caller(who)
        # Read by the router too, so that a route can't be reached past this check.
        if checked:
            scope.setdefault("state", {})["caller"] = who
        length = headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > self._limit(scope)):
            return self._too_large(scope)
        return None

    async def _socket(self, scope: Scope, receive: Receive, send: Send) -> None:
        """The same check before the handshake is answered. A refusal reaches the browser as 403."""
        headers = Headers(scope=scope)
        structlog.contextvars.clear_contextvars()
        checked = route_path(scope).startswith("/api/")
        # No span: a socket stays open for as long as the screen does.
        with traced("socket", record=False):
            if not checked or await self._refusal(scope, headers) is not None:
                log.info("socket_refused", path=scope["path"])
                await send({"type": "websocket.close", "code": 1008})
                return
            await self.app(scope, receive, send)

    def _limit(self, scope: Scope) -> int:
        """Uploading a file is the one request that may be large."""
        upload = scope.get("method") == "POST" and route_path(scope) == FILE_UPLOAD
        return max(self._max_body, self._max_file) if upload else self._max_body

    def _too_large(self, scope: Scope) -> Response:
        return error_response(
            413, "payload_too_large", f"The request body is over {self._limit(scope)} bytes."
        )

    async def _read_body(self, scope: Scope, receive: Receive) -> bytes | None:
        """The whole body, or None once it passes the limit. Chunked uploads have no length."""
        if scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return b""
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] != "http.request":
                return bytes(body)
            body += message.get("body", b"")
            if len(body) > self._limit(scope):
                return None
            if not message.get("more_body", False):
                return bytes(body)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await self._socket(scope, receive, send)
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        structlog.contextvars.clear_contextvars()
        # Health checks and the web app's files would bury the rest in the viewer.
        record = route_path(scope).startswith("/api/")
        with traced("request", headers.get("x-request-id", ""), record=record) as span:
            await self._respond(scope, headers, receive, send, span)

    async def _respond(
        self, scope: Scope, headers: Headers, receive: Receive, send: Send, span: Span
    ) -> None:
        started = time.perf_counter()
        status = 500
        response_started = False

        async def timed_send(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                out = MutableHeaders(scope=message)
                out["X-Request-ID"] = trace_id()
                out["Server-Timing"] = f"app;dur={(time.perf_counter() - started) * 1000:.2f}"
                out["X-Content-Type-Options"] = "nosniff"
                for name, value in _SECURITY_HEADERS.items():
                    out.setdefault(name, value)
                if scope.get("scheme") == "https":
                    out["Strict-Transport-Security"] = _HSTS
            await send(message)

        try:
            refused = await self._refusal(scope, headers)
            body = None if refused is not None else await self._read_body(scope, receive)
            if refused is None and body is None:
                refused = self._too_large(scope)
            elif body is not None and _has_null(scope, body):
                refused = error_response(
                    422, "invalid_request", "The request has a null character in it."
                )
            if refused is not None:
                await refused(scope, receive, timed_send)
            else:
                await self.app(scope, _replay(body or b"", receive), timed_send)
        except Exception:
            log.exception("request_failed", method=scope["method"], path=scope["path"])
            if response_started:
                raise
            await error_response(500, "internal_error", "Something went wrong on our side.")(
                scope, receive, timed_send
            )
        finally:
            # The route's template, as in the metrics: a raw path can name a stock or an order.
            route = getattr(scope.get("route"), "path", "unmatched")
            span.update_name(f"{scope['method']} {route}")
            span.set_attribute("http.response.status_code", status)
            if status >= 500:
                span.set_status(StatusCode.ERROR)
            log.info(
                "request",
                method=scope["method"],
                path=scope["path"],
                status=status,
                ms=round((time.perf_counter() - started) * 1000, 2),
            )


def install_error_handlers(app: FastAPI) -> None:
    async def on_api_error(connection: HTTPConnection, exc: Exception) -> Response | None:
        assert isinstance(exc, ApiError)  # noqa: S101 - narrows the type for mypy
        if isinstance(connection, WebSocket):  # such as a role that is too low
            await connection.close(1008)
            return None
        return api_error_response(exc)

    async def on_database_error(_: Request, exc: Exception) -> Response:
        if not is_database_down(exc):
            raise exc
        log.warning("database_unavailable", error=type(exc).__name__)
        return error_response(503, "unavailable", DATABASE_DOWN)

    async def on_tool_error(_: Request, exc: Exception) -> Response:
        code: ErrorCode = "no_prices_loaded" if isinstance(exc, NoPrices) else "tool_error"
        return error_response(400, code, str(exc))

    async def on_validation(_: Request, exc: Exception) -> Response:
        assert isinstance(exc, RequestValidationError)  # noqa: S101
        # Only the location and reason: echoing the input back could reflect a secret.
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'] if p != 'body') or 'body'}: {e['msg']}"
            for e in exc.errors()[:5]
        )
        return error_response(422, "invalid_request", f"The request isn't valid: {problems}")

    async def on_http(_: Request, exc: Exception) -> Response:
        assert isinstance(exc, HTTPException)  # noqa: S101
        messages = {404: "There is nothing at this address.", 405: "That method isn't allowed."}
        code = _CODES.get(exc.status_code, "error")
        response = error_response(
            exc.status_code, code, messages.get(exc.status_code, str(exc.detail))
        )
        response.headers.update(exc.headers or {})
        return response

    app.add_exception_handler(ApiError, on_api_error)  # type: ignore[arg-type]  # takes both
    app.add_exception_handler(ToolError, on_tool_error)
    app.add_exception_handler(SQLAlchemyError, on_database_error)
    app.add_exception_handler(RequestValidationError, on_validation)
    app.add_exception_handler(HTTPException, on_http)
