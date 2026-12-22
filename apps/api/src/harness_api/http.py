"""Request plumbing: ids, timing, auth, body limits, JSON responses and the error shape."""

from __future__ import annotations

import hmac
import re
import time
import uuid
from typing import Any

import orjson
import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from harness.tools import ToolError
from pydantic import BaseModel
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = structlog.get_logger("harness_api.http")

_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_CODES = {
    400: "invalid_request",
    401: "unauthorized",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "invalid_request",
    422: "invalid_request",
    429: "too_many_requests",
    503: "unavailable",
}


class ApiError(Exception):
    """A failure with a code and a sentence that are both safe to send to the client."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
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


def error_response(status: int, code: str, message: str) -> Response:
    return json_response({"error": {"code": code, "message": message}}, status)


def _replay(body: bytes, receive: Receive) -> Receive:
    sent = False

    async def replay() -> Message:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return replay


class RequestMiddleware:
    """One pure ASGI layer, so the per-request cost stays in microseconds."""

    def __init__(self, app: ASGIApp, *, token: str | None, max_body_bytes: int) -> None:
        self.app = app
        self._token = token.encode() if token else None
        self._max_body = max_body_bytes

    def _refusal(self, scope: Scope, headers: Headers) -> Response | None:
        if self._token is not None and scope["path"].startswith("/api/"):
            scheme, _, given = headers.get("authorization", "").partition(" ")
            matches = hmac.compare_digest(given.strip().encode(), self._token)
            if scheme.lower() != "bearer" or not matches:
                refused = error_response(401, "unauthorized", "This API needs a valid token.")
                refused.headers["WWW-Authenticate"] = "Bearer"
                return refused
        length = headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > self._max_body):
            return self._too_large()
        return None

    def _too_large(self) -> Response:
        return error_response(
            413, "payload_too_large", f"The request body is over {self._max_body} bytes."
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
            if len(body) > self._max_body:
                return None
            if not message.get("more_body", False):
                return bytes(body)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        headers = Headers(scope=scope)
        given_id = headers.get("x-request-id", "")
        request_id = given_id if _REQUEST_ID.match(given_id) else uuid.uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        status = 500
        response_started = False

        async def timed_send(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                out = MutableHeaders(scope=message)
                out["X-Request-ID"] = request_id
                out["Server-Timing"] = f"app;dur={(time.perf_counter() - started) * 1000:.2f}"
                out["X-Content-Type-Options"] = "nosniff"
                out.setdefault("Cache-Control", "no-store")
            await send(message)

        try:
            refused = self._refusal(scope, headers)
            body = None if refused is not None else await self._read_body(scope, receive)
            if refused is None and body is None:
                refused = self._too_large()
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
            log.info(
                "request",
                method=scope["method"],
                path=scope["path"],
                status=status,
                ms=round((time.perf_counter() - started) * 1000, 2),
            )


def install_error_handlers(app: FastAPI) -> None:
    async def on_api_error(_: Request, exc: Exception) -> Response:
        assert isinstance(exc, ApiError)  # noqa: S101 - narrows the type for mypy
        return error_response(exc.status, exc.code, exc.message)

    async def on_tool_error(_: Request, exc: Exception) -> Response:
        return error_response(400, "tool_error", str(exc))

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

    app.add_exception_handler(ApiError, on_api_error)
    app.add_exception_handler(ToolError, on_tool_error)
    app.add_exception_handler(RequestValidationError, on_validation)
    app.add_exception_handler(HTTPException, on_http)
