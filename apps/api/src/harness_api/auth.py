"""Login, sessions and the decision on who may call the API.

There are three ways in: a session cookie (a person), a bearer token (a script) and, when neither a
password nor a token is set, a request from this very machine. Everything else is refused.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import structlog
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import Headers
from starlette.requests import cookie_parser
from starlette.types import Scope

from harness_api.audit import Audit
from harness_api.context import Caller
from harness_api.db import LoginAttemptRow, LoginSessionRow, Sessions, is_database_down
from harness_api.http import DATABASE_DOWN, ApiError, route_path
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.auth")

COOKIE = "harness_session"
SESSION_PATH = "/api/v1/session"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_WINDOW = timedelta(minutes=15)
_TOUCH_EVERY = timedelta(seconds=60)
_LOCAL_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True, slots=True)
class Login:
    id_hash: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def same_secret(given: str, expected: str) -> bool:
    """Compare digests, so neither the content nor the length shows in the time taken."""
    return hmac.compare_digest(_digest(given), _digest(expected))


class Logins:
    """Server-side sessions. The database holds a keyed hash of each id and never the id itself.

    The password is part of the key, so changing it ends every session.
    """

    def __init__(self, sessions: Sessions, audit: Audit, settings: Settings) -> None:
        self._sessions = sessions
        self._audit = audit
        password = settings.harness_password
        self._password = password.get_secret_value() if password else None
        self._key = _digest(f"harness-session:{self._password}")
        self.lifetime = timedelta(hours=settings.session_hours)
        self._idle = timedelta(minutes=settings.session_idle_minutes)
        self._per_client = settings.login_attempts_per_client
        self._in_total = settings.login_attempts_total
        self._known: OrderedDict[str, tuple[float, Login]] = OrderedDict()

    def _hash(self, session_id: str) -> str:
        return hmac.new(self._key, session_id.encode(), hashlib.sha256).hexdigest()

    async def login(self, password: str, client: str, old_id: str | None) -> str:
        """Check the password and return a new session id. A session sent along is ended."""
        if self._password is None:
            raise ApiError(409, "login_off", "Login is off. Set HARNESS_PASSWORD to turn it on.")
        await self._count_attempt(client)
        if not same_secret(password, self._password):
            async with self._sessions.begin() as session:
                await self._audit.add(session, "session.refused", after={"client": client})
            raise ApiError(401, "wrong_password", "That password isn't right.")
        now = datetime.now(UTC)
        session_id = secrets.token_urlsafe(32)
        id_hash = self._hash(session_id)
        async with self._sessions.begin() as session:
            gone = [self._hash(old_id)] if old_id else []
            await session.execute(
                delete(LoginSessionRow).where(
                    LoginSessionRow.id_hash.in_(gone)
                    | (LoginSessionRow.expires_at <= now)
                    | (LoginSessionRow.last_seen_at <= now - self._idle)
                )
            )
            await session.execute(
                insert(LoginSessionRow).values(
                    id_hash=id_hash,
                    created_at=now,
                    last_seen_at=now,
                    expires_at=now + self.lifetime,
                )
            )
            await session.execute(delete(LoginAttemptRow).where(LoginAttemptRow.client == client))
            await self._audit.add(
                session,
                "session.login",
                target=id_hash[:8],
                after={"session": id_hash[:8], "client": client},
            )
        for old in gone:
            self._known.pop(old, None)
        return session_id

    async def _count_attempt(self, client: str) -> None:
        """Counted in the database, so it holds across processes, restarts and without Redis.

        The try is saved before the password is looked at, so parallel tries can't slip through.
        """
        now = datetime.now(UTC)
        async with self._sessions.begin() as session:
            await session.execute(
                delete(LoginAttemptRow).where(LoginAttemptRow.at <= now - _WINDOW)
            )
            attempt = await session.scalar(
                insert(LoginAttemptRow).values(client=client, at=now).returning(LoginAttemptRow.id)
            )
        async with self._sessions.begin() as session:
            total = await session.scalar(select(func.count()).select_from(LoginAttemptRow)) or 0
            mine = (
                await session.scalar(
                    select(func.count())
                    .select_from(LoginAttemptRow)
                    .where(LoginAttemptRow.client == client)
                )
                or 0
            )
            if mine <= self._per_client and total <= self._in_total:
                return
            # A refused try doesn't count, or a waiting person would never get back in.
            await session.execute(delete(LoginAttemptRow).where(LoginAttemptRow.id == attempt))
        log.warning("login_limited", client=client)
        raise ApiError(
            429,
            "too_many_requests",
            "Too many login tries. Wait 15 minutes and try again.",
            headers={"Retry-After": str(int(_WINDOW.total_seconds()))},
        )

    async def find(self, session_id: str, *, reading: bool) -> Login | None:
        id_hash = self._hash(session_id)
        now = datetime.now(UTC)
        try:
            login = await self._load(id_hash, now)
        except SQLAlchemyError as error:
            if not is_database_down(error):
                raise
            login = self._remembered(id_hash) if reading else None
            if login is None:
                raise ApiError(503, "unavailable", DATABASE_DOWN) from error
            return login if login.expires_at > now else None
        if login is None:
            self._known.pop(id_hash, None)
            return None
        self._known[id_hash] = (time.monotonic(), login)
        self._known.move_to_end(id_hash)
        while len(self._known) > 256:
            self._known.popitem(last=False)
        return login

    async def _load(self, id_hash: str, now: datetime) -> Login | None:
        async with self._sessions() as session:
            row = await session.get(LoginSessionRow, id_hash)
            if (
                row is None
                or not hmac.compare_digest(row.id_hash, id_hash)
                or row.expires_at <= now
                or row.last_seen_at <= now - self._idle
            ):
                return None
            if now - row.last_seen_at > _TOUCH_EVERY:
                await session.execute(
                    update(LoginSessionRow)
                    .where(LoginSessionRow.id_hash == id_hash)
                    .values(last_seen_at=now)
                )
                await session.commit()
            return Login(row.id_hash, row.created_at, row.last_seen_at, row.expires_at)

    def _remembered(self, id_hash: str) -> Login | None:
        """While the database is down, a session seen here lately may still read prices."""
        seen, login = self._known.get(id_hash, (0.0, None))
        return login if time.monotonic() - seen < self._idle.total_seconds() else None

    async def logout(self, session_id: str) -> None:
        id_hash = self._hash(session_id)
        self._known.pop(id_hash, None)
        async with self._sessions.begin() as session:
            ended = await session.scalar(
                delete(LoginSessionRow)
                .where(LoginSessionRow.id_hash == id_hash)
                .returning(LoginSessionRow.id_hash)
            )
            if ended is not None:
                await self._audit.add(
                    session,
                    "session.logout",
                    target=id_hash[:8],
                    after={"session": id_hash[:8]},
                )


def _host(value: str) -> str:
    """The name in a Host header, without the port."""
    try:
        return (urlsplit(f"//{value}").hostname or "").lower()
    except ValueError:
        return ""


def _origin_parts(scheme: str, netloc: str) -> tuple[str, int] | None:
    try:
        parts = urlsplit(f"//{netloc}")
        port = parts.port or _PORTS.get(scheme)
    except ValueError:
        return None
    if not parts.hostname or parts.username is not None or port is None:
        return None
    return parts.hostname.lower(), port


def _loopback(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    return (mapped or ip).is_loopback


def client_key(scope: Scope) -> str:
    """The caller's address. One IPv6 customer holds a whole /64, so that counts as one."""
    address = str((scope.get("client") or ("unknown",))[0])
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address[:64]
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is None:
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(getattr(ip, "ipv4_mapped", None) or ip)


def session_cookie(headers: Headers) -> str | None:
    value = cookie_parser(headers.get("cookie", "")).get(COOKIE)
    return value or None


def wants_secure_cookie(headers: Headers) -> bool:
    return _host(headers.get("host", "")) not in _LOCAL_NAMES


class Access:
    def __init__(self, settings: Settings) -> None:
        token = settings.harness_api_token
        self._token = token.get_secret_value() if token else None
        self.login_required = self._token is not None or settings.harness_password is not None
        self._allow_open = settings.allow_open_api
        self._origins = frozenset(settings.cors_origins)
        self._fresh = timedelta(minutes=settings.fresh_login_minutes)

    async def check(self, scope: Scope, headers: Headers, logins: Logins) -> Caller:
        """The caller, or an ApiError that says why not."""
        client = client_key(scope)
        authorization = headers.get("authorization")
        if authorization is not None and self._token is not None:
            scheme, _, given = authorization.partition(" ")
            if scheme.lower() == "bearer" and same_secret(given.strip(), self._token):
                return Caller("token", client)
            raise _unauthorized()
        cookie = session_cookie(headers)
        reading = scope["method"] in SAFE_METHODS
        if not reading:
            self._check_origin(scope, headers, needed=cookie is not None)
        if route_path(scope) == SESSION_PATH:
            return Caller("anonymous", client)
        if not self.login_required:
            if (problem := self._open_problem(scope, headers)) is not None:
                raise ApiError(403, "forbidden", problem)
            return Caller("local", client, fresh=True)
        login = await logins.find(cookie, reading=reading) if cookie else None
        if login is None:
            raise _unauthorized()
        fresh = datetime.now(UTC) - login.created_at <= self._fresh
        return Caller("session", client, session=login.id_hash[:8], fresh=fresh)

    async def is_authenticated(self, scope: Scope, headers: Headers, logins: Logins) -> bool:
        if not self.login_required:
            return self._open_problem(scope, headers) is None
        cookie = session_cookie(headers)
        return cookie is not None and await logins.find(cookie, reading=True) is not None

    def _check_origin(self, scope: Scope, headers: Headers, *, needed: bool) -> None:
        origins = headers.getlist("origin")
        if not origins and not needed:
            return  # curl and scripts; a browser always sends Origin on a write
        if len(origins) != 1 or not self._origin_allowed(origins[0], scope, headers):
            raise ApiError(403, "forbidden", "This request came from another site.")

    def _origin_allowed(self, origin: str, scope: Scope, headers: Headers) -> bool:
        if origin in self._origins:
            return True
        scheme, separator, netloc = origin.partition("://")
        if not separator or scheme not in _PORTS:  # also covers "null"
            return False
        # Behind a TLS proxy we see http while the page is https. The reverse is never ours.
        if scheme != "https" and scope.get("scheme") == "https":
            return False
        ours = _origin_parts(scheme, headers.get("host", ""))
        return ours is not None and _origin_parts(scheme, netloc) == ours

    def _open_problem(self, scope: Scope, headers: Headers) -> str | None:
        """With no password and no token, only this machine may call.

        The Host is checked too: a web page can point its own name at 127.0.0.1 (DNS rebinding),
        but the browser still sends that name. A forwarded request comes from somewhere else.
        """
        if self._allow_open:
            return None
        local = (
            _loopback(str((scope.get("client") or ("",))[0]))
            and _host(headers.get("host", "")) in _LOCAL_NAMES
            and "x-forwarded-for" not in headers
            and "forwarded" not in headers
        )
        if local:
            return None
        return (
            "No password or token is set, so the API only answers this machine. "
            "Set HARNESS_PASSWORD or HARNESS_API_TOKEN, or set ALLOW_OPEN_API=true to let "
            "anyone who can reach it in."
        )


def _unauthorized() -> ApiError:
    return ApiError(
        401, "unauthorized", "Log in or send a valid token.", headers={"WWW-Authenticate": "Bearer"}
    )
