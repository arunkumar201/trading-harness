"""Login, sessions and the decision on who may call the API.

There are three ways in:

* a session cookie: a person, with the role of their user. The one password in the settings signs
  in the owner, who is an admin.
* a bearer token: a script, which is a trader.
* a request from this very machine, as an admin, while there is no password, no token and no user.

Everything else is refused. ``roles`` says what each caller may do, ``users`` keeps the people, and
``account`` is what each of them may change about their own login.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import math
import secrets
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import structlog
from sqlalchemy import ColumnElement, delete, insert, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import Headers
from starlette.requests import HTTPConnection, cookie_parser
from starlette.types import Scope

from harness_api.audit import Audit
from harness_api.auth import two_step
from harness_api.auth.users import Users
from harness_api.context import FIRST_ORGANISATION, PLATFORM, Caller, Role, Step, acting_as, caller
from harness_api.db import (
    LoginAttemptRow,
    LoginSessionRow,
    LoginStepRow,
    OrganisationRow,
    Sessions,
    UserRow,
    is_database_down,
)
from harness_api.http import DATABASE_DOWN, ApiError, route_path
from harness_api.organisations import Organisations
from harness_api.settings import Settings
from harness_api.tenancy import across, current_organisation

log = structlog.get_logger("harness_api.auth")

COOKIE = "harness_session"
STEP_COOKIE = "harness_login_step"
SESSION_PATH = "/api/v1/session"
CODE_PATH = f"{SESSION_PATH}/code"
LINK_PATHS = ("/api/v1/join/look", "/api/v1/join")
"""For whoever has an invitation link, and no account yet."""
WAYS_PATH = f"{SESSION_PATH}/ways"
FORGOT_PATH = f"{SESSION_PATH}/forgot"
COMPANY_PATH = f"{SESSION_PATH}/company"
COMPANY_DONE_PATH = f"{COMPANY_PATH}/finish"
OPEN_PATHS = frozenset(
    (SESSION_PATH, CODE_PATH, *LINK_PATHS, WAYS_PATH, FORGOT_PATH, COMPANY_PATH, COMPANY_DONE_PATH)
)
"""They answer before anyone has signed in, and never look at who asks."""
STEP_MINUTES = 5
"""How long the second step may take after the password."""
PRICE_STREAM_PATH = "/api/v1/market/stream"
"""A read that stays open, so no other site's page may hold one."""
IDLE_HEADER = "x-user-idle"
"""The web app sends it with calls that it makes while nobody touches the screen."""
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_WINDOW = timedelta(minutes=15)
_TOUCH_EVERY = timedelta(seconds=60)
_TEMPORARY_FOR = timedelta(days=7)
_LOCAL_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
_NO_ANSWER_YET = (
    "The database hasn't answered since the start, so your access is still being checked. "
    "Nothing was changed. Prices still work."
)
_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True, slots=True)
class Login:
    id_hash: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    role: Role
    user: str
    user_id: str
    organisation_id: str
    organisation: str  # its name, for the screen
    slug: str
    operator: bool = False
    step: Step | None = None
    company: bool = False
    proved_at: datetime | None = None
    """When this person last showed who they are, if we know. What needs a recent sign-in asks."""


@dataclass(frozen=True, slots=True)
class Opened:
    """What a right password gives: a session, or the ticket for the second step."""

    session: str | None = None
    step: str | None = None


@dataclass(frozen=True, slots=True)
class Device:
    """Where a sign-in comes from, for the person's own list of sessions."""

    client: str
    agent: str = ""


@dataclass(frozen=True, slots=True)
class Proof:
    """How somebody showed who they are. ``at`` is for a company's provider: when, if it said."""

    company: bool = False
    at: datetime | None = None


PASSWORD = Proof()
Notice = Callable[[UserRow, Device], None]


NO_ORGANISATION = "?"
"""Stands for a sign-in address that is nobody's, so that it answers like a wrong password."""


def within(organisation: str) -> AbstractContextManager[None]:
    """Work on this organisation's rows. Only for one that a login, a cookie or a link gave."""
    return acting_as(replace(caller(), organisation_id=organisation))


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def same_secret(given: str, expected: str) -> bool:
    """Compare digests, so neither the content nor the length shows in the time taken."""
    return hmac.compare_digest(_digest(given), _digest(expected))


class Logins:
    """Server-side sessions. The database holds a keyed hash of each id and never the id itself.

    The password is part of the key, so changing it ends every session.
    """

    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        settings: Settings,
        check_seats: Callable[[AsyncSession], Awaitable[None]] | None = None,
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        password = settings.harness_password
        self._password = password.get_secret_value() if password else None
        # A version from before the roles used another prefix. So after a step back to it, nobody's
        # session goes on as the owner's.
        self._key = _digest(f"harness-role-session:{self._password}")
        self.lifetime = timedelta(hours=settings.session_hours)
        self.idle = timedelta(minutes=settings.session_idle_minutes)
        self._touch_every = min(_TOUCH_EVERY, self.idle / 10)
        self.seal = two_step.Seal(settings.two_step_secret)
        self._two_step_required = settings.two_step_required
        self._per_name = settings.login_attempts_per_name
        self._per_client = settings.login_attempts_per_client
        self._in_total = settings.login_attempts_total
        self.organisations = Organisations(sessions)
        self.on_new_device: Notice = lambda user, device: None
        """Called after somebody signed in from where they have no other session."""
        self._known: OrderedDict[str, tuple[float, Login]] = OrderedDict()
        self.users = Users(
            sessions,
            audit,
            on_change=self.forget,
            name_hash=self._name_hash,
            check_seats=check_seats,
        )

    def _hash(self, session_id: str) -> str:
        return hmac.new(self._key, session_id.encode(), hashlib.sha256).hexdigest()

    def hashed(self, secret: str) -> str:
        """Of a random secret that a browser keeps, to find what it belongs to."""
        return self._hash(secret)

    def _name_hash(self, name: str) -> str:
        """Of the name in its organisation: another customer may have someone of that name."""
        where = current_organisation()
        return self._hash(f"name:{name}" if where == FIRST_ORGANISATION else f"name:{where}/{name}")

    def forget(self) -> None:
        """Someone's access changed, so ask the database about everyone again."""
        self._known.clear()

    @property
    def has_owner(self) -> bool:
        """Whether the settings have a password that signs in the owner."""
        return self._password is not None

    async def owner_still_signs_in(self) -> bool:
        """Whether what was made with no account of one's own, by the owner's password or on this
        machine with no login set up, still stands. The first account ends the second."""
        return self.has_owner or await self.users.exist() is False

    def known(self, session_id: str) -> Login | None:
        """A login that ``find`` returned just now."""
        return self._known.get(self._hash(session_id), (0.0, None))[1]

    def needs_two_step(self, role: Role) -> bool:
        """Whether the settings ask people with this role for an authenticator app."""
        asked = self._two_step_required
        return asked == "everyone" or (asked == "admins" and role is Role.ADMIN)

    def must_have_two_step(self, user: UserRow) -> bool:
        """An operator always does, whatever the settings say."""
        return user.operator or self.needs_two_step(Role(user.role))

    async def login(
        self,
        password: str,
        device: Device,
        old_id: str | None,
        name: str | None = None,
        slug: str | None = None,
    ) -> Opened:
        """Check the password and open a session. A session sent along is ended.

        Without a name it is the owner, with the password from the settings. Someone with two-step
        sign-in gets no session yet, only a ticket for ``second_step``. ``slug`` is from the sign-in
        address of an organisation. An unknown one gets the answer of a wrong password.
        """
        if name is None and slug is not None:
            raise ApiError(422, "invalid_request", "Enter your name too.")
        organisation = await self.organisations.by_slug(slug)
        with within(organisation.id if organisation is not None else NO_ORGANISATION):
            opened = await self._login(password, device, old_id, name, organisation)
        if opened.session is not None and old_id:
            await self.logout(old_id)  # one of another organisation is still there
        return opened

    async def _login(
        self,
        password: str,
        device: Device,
        old_id: str | None,
        name: str | None,
        organisation: OrganisationRow | None,
    ) -> Opened:
        if name is None and self._password is None:
            if await self.users.exist():
                raise ApiError(409, "login_off", "Enter your name too. No owner password is set.")
            raise ApiError(
                409, "login_off", "Nobody can sign in yet. The first account is still to be made."
            )
        attempt, last = await self.count_attempt(device.client, name)
        user = await self.users.find(name) if name is not None else None
        if name is not None:
            right = await self.users.right_password(user, password)
        else:
            right = same_secret(password, self._password or "")
        if not right:
            # The name is only noted when it exists: people type a password there by mistake.
            with within(PLATFORM if organisation is None else organisation.id):
                await self.note_refusal("session.refused", device.client, user, last)
            what = "password" if name is None else "name or password"
            raise ApiError(401, "wrong_password", f"That {what} isn't right.")
        _check_open(user)
        if organisation is None or organisation.suspended_at is not None:
            raise suspended()
        async with self._sessions.begin() as session:
            if user is not None and not await self.users.unchanged(session, user):
                raise ApiError(401, "wrong_password", "That name or password isn't right.")
            # Only this try, or signing in would give any user new guesses at another's password.
            await session.execute(delete(LoginAttemptRow).where(LoginAttemptRow.id == attempt))
            if user is not None and two_step.enabled_now(user):
                return Opened(step=await self.open_step(session, user))
            new = user is not None and await self.is_new_device(session, user, device)
            opened = await self.open_session(session, user, device, old_id)
        if new and user is not None:
            self.on_new_device(user, device)
        return Opened(session=opened)

    async def is_new_device(self, session: AsyncSession, user: UserRow, device: Device) -> bool:
        """Whether none of this person's sessions is from this address and browser."""
        same = select(LoginSessionRow.id_hash).where(
            LoginSessionRow.user_id == user.id,
            LoginSessionRow.client == device.client[:64],
            LoginSessionRow.agent == device.agent[:200],
        )
        return await session.scalar(same.limit(1)) is None

    async def second_step(
        self, code: str, step_id: str | None, device: Device, old_id: str | None
    ) -> str:
        """The code from the authenticator app, or a recovery code. Returns a new session id."""
        user = await self.waiting_user(step_id) if step_id else None
        if user is None or step_id is None:
            raise ApiError(
                401, "unauthorized", "The sign-in took too long. Enter your password again."
            )
        with within(user.organisation_id):
            opened = await self._second_step(code, step_id, user, device, old_id)
        if old_id:
            await self.logout(old_id)
        return opened

    async def _second_step(
        self, code: str, step_id: str, user: UserRow, device: Device, old_id: str | None
    ) -> str:
        attempt, last = await self.count_attempt(device.client, user.name)
        _check_open(user)
        async with self._sessions.begin() as session:
            step = None
            if await self.use_code(session, user, code):
                gone = delete(LoginStepRow).where(LoginStepRow.id_hash == self._hash(step_id))
                # Deleted once, so two answers to one password can't open two sessions.
                step = (
                    await session.execute(
                        gone.returning(LoginStepRow.company, LoginStepRow.proved_at)
                    )
                ).first()
            if step is not None:
                await session.execute(delete(LoginAttemptRow).where(LoginAttemptRow.id == attempt))
                new = await self.is_new_device(session, user, device)
                proof = Proof(step.company, step.proved_at)
                opened = await self.open_session(session, user, device, old_id, proof)
        if step is not None:
            if new:
                self.on_new_device(user, device)
            return opened
        await self.note_refusal("session.code_refused", device.client, user, last)
        raise ApiError(
            401,
            "wrong_code",
            "That code isn't right. Wait for the next one and try again."
            if two_step.is_app_code(code)
            else "That recovery code isn't right, or it was used already. Try another one.",
        )

    async def use_code(self, session: AsyncSession, user: UserRow, code: str) -> bool:
        if user.totp_secret is None:
            return False
        secret = self.seal.open(user.totp_secret, user.id)
        if await two_step.use_app_code(session, user, secret, code):
            return True
        if not await two_step.use_recovery_code(session, user.id, code):
            return False
        left = await two_step.codes_left(session, user.id)
        await self._audit.add(
            session,
            "session.recovery_code",
            target=user.name,
            after={"user": user.name, "left": left},
        )
        return True

    async def open_step(self, session: AsyncSession, user: UserRow, proof: Proof = PASSWORD) -> str:
        now, step_id = datetime.now(UTC), secrets.token_urlsafe(32)
        await session.execute(delete(LoginStepRow).where(LoginStepRow.expires_at <= now))
        await session.execute(
            insert(LoginStepRow).values(
                id_hash=self._hash(step_id),
                user_id=user.id,
                expires_at=now + timedelta(minutes=STEP_MINUTES),
                company=proof.company,
                proved_at=proof.at,
            )
        )
        return step_id

    async def waiting_user(self, step_id: str) -> UserRow | None:
        """Whose password was right a moment ago, by the ticket in the browser."""
        with across("sign_in"):
            return await self._waiting_user(step_id)

    async def _waiting_user(self, step_id: str) -> UserRow | None:
        async with self._sessions() as session:
            user: UserRow | None = await session.scalar(
                select(UserRow)
                .join(LoginStepRow, LoginStepRow.user_id == UserRow.id)
                .where(
                    LoginStepRow.id_hash == self._hash(step_id),
                    LoginStepRow.expires_at > datetime.now(UTC),
                )
            )
        return user

    async def open_session(
        self,
        session: AsyncSession,
        user: UserRow | None,
        device: Device,
        old_id: str | None,
        proof: Proof = PASSWORD,
    ) -> str:
        now, session_id = datetime.now(UTC), secrets.token_urlsafe(32)
        id_hash = self._hash(session_id)
        gone = [self._hash(old_id)] if old_id else []
        await session.execute(
            delete(LoginSessionRow).where(
                LoginSessionRow.id_hash.in_(gone)
                | (LoginSessionRow.expires_at <= now)
                | (LoginSessionRow.last_seen_at <= now - self.idle)
            )
        )
        await session.execute(
            insert(LoginSessionRow).values(
                id_hash=id_hash,
                user_id=user.id if user else None,
                created_at=now,
                last_seen_at=now,
                expires_at=now + self.lifetime,
                client=device.client[:64],
                agent=device.agent[:200],
                company=proof.company,
                proved_at=proof.at,
            )
        )
        if user is not None:
            await session.execute(
                update(UserRow).where(UserRow.id == user.id).values(last_login_at=now)
            )
        who = {"session": id_hash[:8], "client": device.client}
        await self._audit.add(
            session,
            "session.login",
            target=id_hash[:8],
            after=who
            | ({"user": user.name} if user else {})
            | ({"company": True} if proof.company else {}),
        )
        for old in gone:
            self._known.pop(old, None)
        return session_id

    async def note_refusal(
        self, action: str, client: str, user: UserRow | None, last: bool
    ) -> None:
        tried = {"client": client} | ({"user": user.name} if user else {})
        async with self._sessions.begin() as session:
            await self._audit.add(session, action, after=tried)
            if last:  # once, and not for each try after it
                await self._audit.add(session, "session.locked", after=tried)

    async def forgive(self, attempt: int | None) -> None:
        """This try was right, so it doesn't count."""
        async with self._sessions.begin() as session:
            await session.execute(delete(LoginAttemptRow).where(LoginAttemptRow.id == attempt))

    async def count_attempt(self, client: str, name: str | None) -> tuple[int | None, bool]:
        """Counted in the database, so it holds across processes, restarts and without Redis.

        The try is saved before the password is looked at, so parallel tries can't slip through.
        Returns its id, and whether it is the last one before the wait. Counted for the address, and
        for the name from everywhere, whether or not there is such a user.
        """
        now = datetime.now(UTC)
        name_hash = self._name_hash(name) if name is not None else None
        async with self._sessions.begin() as session:
            await session.execute(
                delete(LoginAttemptRow).where(LoginAttemptRow.at <= now - _WINDOW)
            )
            attempt = await session.scalar(
                insert(LoginAttemptRow)
                .values(
                    client=client,
                    at=now,
                    name_hash=name_hash,
                    organisation_id=current_organisation(),
                )
                .returning(LoginAttemptRow.id)
            )
        limits: list[tuple[int, ColumnElement[bool]]] = [
            (self._per_client, LoginAttemptRow.client == client),
            (self._in_total, LoginAttemptRow.organisation_id == current_organisation()),
        ]
        if name_hash is not None:
            limits.append((self._per_name, LoginAttemptRow.name_hash == name_hash))
        waits: list[timedelta] = []
        last = False
        async with self._sessions.begin() as session:
            for limit, which in limits:
                tries = (
                    await session.scalars(
                        select(LoginAttemptRow.at)
                        .where(which, LoginAttemptRow.id != attempt)
                        .order_by(LoginAttemptRow.at.desc())
                        .limit(limit)
                    )
                ).all()
                if len(tries) >= limit:  # until the oldest of them is out of the window
                    waits.append(tries[-1] + _WINDOW - now)
                last = last or len(tries) == limit - 1
            if not waits:
                return attempt, last
            # A refused try doesn't count, or a waiting person would never get back in.
            await session.execute(delete(LoginAttemptRow).where(LoginAttemptRow.id == attempt))
        log.warning("login_limited", client=client)
        seconds = max(1, math.ceil(max(waits).total_seconds()))
        minutes = math.ceil(seconds / 60)
        raise ApiError(
            429,
            "too_many_requests",
            f"Too many login tries. Wait {minutes} {'minute' if minutes == 1 else 'minutes'} and "
            "try again.",
            headers={"Retry-After": str(seconds)},
        )

    async def find(self, session_id: str, *, reading: bool, touch: bool = True) -> Login | None:
        """The login of this session. ``touch`` counts the call as use, which puts off its end."""
        id_hash = self._hash(session_id)
        now = datetime.now(UTC)
        try:
            with across("sign_in"):
                login = await self._load(id_hash, now, touch)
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

    async def _load(self, id_hash: str, now: datetime, touch: bool) -> Login | None:
        async with self._sessions() as session:
            found = (
                await session.execute(
                    select(LoginSessionRow, UserRow, OrganisationRow)
                    .outerjoin(UserRow, UserRow.id == LoginSessionRow.user_id)
                    .join(OrganisationRow, OrganisationRow.id == LoginSessionRow.organisation_id)
                    .where(LoginSessionRow.id_hash == id_hash)
                )
            ).first()
            if found is None:
                return None
            row, user, organisation = found
            if (
                organisation.suspended_at is not None
                or (user is not None and user.organisation_id != row.organisation_id)
                or (row.user_id is not None and user is None)
                or (user is not None and user.disabled_at is not None)
                or not hmac.compare_digest(row.id_hash, id_hash)
                or row.expires_at <= now
                or row.last_seen_at <= now - self.idle
            ):
                return None
            if touch and now - row.last_seen_at > self._touch_every:
                await session.execute(
                    update(LoginSessionRow)
                    .where(LoginSessionRow.id_hash == id_hash)
                    .values(last_seen_at=now)
                )
                await session.commit()
                row_seen = now
            else:
                row_seen = row.last_seen_at
            return Login(
                row.id_hash,
                row.created_at,
                row_seen,
                row.expires_at,
                role=Role(user.role) if user else Role.ADMIN,
                user=user.name if user else "",
                user_id=user.id if user else "",
                organisation_id=organisation.id,
                organisation=organisation.name,
                slug=organisation.slug,
                # The password from the settings is the way in when nobody else can manage things.
                operator=organisation.id == FIRST_ORGANISATION and (user is None or user.operator),
                step=self._step_of(user, row.company) if user else None,
                company=row.company,
                # For a company's provider it is when that says so. Its own session may be older.
                proved_at=row.proved_at if row.company else row.created_at,
            )

    def _step_of(self, user: UserRow, company: bool) -> Step | None:
        """What this person has to do before anything else."""
        if user.must_change_password and not company:  # they didn't use the temporary one
            return "change_password"
        if self.must_have_two_step(user) and not two_step.enabled_now(user):
            return "set_up_two_step"
        return None

    def _remembered(self, id_hash: str) -> Login | None:
        """While the database is down, a session seen here lately may still read prices."""
        seen, login = self._known.get(id_hash, (0.0, None))
        return login if time.monotonic() - seen < self.idle.total_seconds() else None

    async def drop_step(self, step_id: str) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                delete(LoginStepRow).where(LoginStepRow.id_hash == self._hash(step_id))
            )

    async def logout(self, session_id: str) -> None:
        id_hash = self._hash(session_id)
        self._known.pop(id_hash, None)
        with across("sign_in"):
            async with self._sessions() as session:
                where = await session.scalar(
                    select(LoginSessionRow.organisation_id).where(
                        LoginSessionRow.id_hash == id_hash
                    )
                )
        if where is not None:
            with within(where):
                await self._logout(id_hash)

    async def _logout(self, id_hash: str) -> None:
        async with self._sessions.begin() as session:
            name = await session.scalar(
                select(UserRow.name)
                .join(LoginSessionRow, LoginSessionRow.user_id == UserRow.id)
                .where(LoginSessionRow.id_hash == id_hash)
            )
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
                    after={"session": id_hash[:8]} | ({"user": name} if name else {}),
                )


def suspended() -> ApiError:
    return ApiError(403, "account_off", "This organisation is suspended. Ask who runs this app.")


def _check_open(user: UserRow | None) -> None:
    """After the right password only, so that a stranger learns nothing about an account."""
    if user is None:
        return
    if user.disabled_at is not None:
        raise ApiError(403, "account_off", "This account is turned off. Ask an admin.")
    chosen = user.password_set_at
    if user.must_change_password and chosen and datetime.now(UTC) - chosen > _TEMPORARY_FOR:
        raise ApiError(
            403, "account_off", "This temporary password has run out. Ask an admin for a new one."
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


def step_cookie(headers: Headers) -> str | None:
    return cookie_parser(headers.get("cookie", "")).get(STEP_COOKIE) or None


def device_of(scope: Scope, headers: Headers) -> Device:
    agent = "".join(c for c in headers.get("user-agent", "") if c.isprintable())
    return Device(client_key(scope), agent[:200])


def wants_secure_cookie(headers: Headers) -> bool:
    return _host(headers.get("host", "")) not in _LOCAL_NAMES


class Access:
    def __init__(self, settings: Settings) -> None:
        token = settings.harness_api_token
        self._token = token.get_secret_value() if token else None
        self.configured = self._token is not None or settings.harness_password is not None
        self._allow_open = settings.allow_open_api
        self._origins = frozenset(settings.cors_origins)
        self._fresh = timedelta(minutes=settings.fresh_login_minutes)

    async def login_required(self, logins: Logins) -> bool:
        return self.configured or await logins.users.exist() is True

    async def check(self, scope: Scope, headers: Headers, logins: Logins) -> Caller:
        """The caller of a request or a WebSocket, or an ApiError that says why not."""
        client = client_key(scope)
        authorization = headers.get("authorization")
        if authorization is not None and self._token is not None:
            scheme, _, given = authorization.partition(" ")
            if scheme.lower() == "bearer" and same_secret(given.strip(), self._token):
                return Caller("token", client, role=Role.TRADER)
            raise _unauthorized()
        cookie = session_cookie(headers)
        socket = scope["type"] == "websocket"  # any page may open one, so it counts as a write
        reading = not socket and scope["method"] in SAFE_METHODS
        if not reading:
            self._check_origin(scope, headers, needed=socket or cookie is not None)
        elif route_path(scope) == PRICE_STREAM_PATH:
            # A browser leaves Origin out when a page reads from its own site.
            self._check_origin(scope, headers, needed=False)
        if route_path(scope) in OPEN_PATHS:
            return Caller("anonymous", client)
        # Screens ask for news all the time. Only a person at the screen puts off the idle end.
        touch = IDLE_HEADER not in headers
        return await self.identify(scope, headers, logins, reading=reading, touch=touch)

    async def still_allows(self, connection: HTTPConnection, logins: Logins, needed: Role) -> bool:
        """Whether someone who was let in may go on, such as with a stream that is still open."""
        who: Caller = connection.state.caller
        if who.kind != "token":  # a token lasts as long as this process
            try:
                # An open screen that nobody uses must not keep the session alive.
                who = await self.identify(connection.scope, connection.headers, logins, touch=False)
            except ApiError:
                return False
        return who.role is not None and who.role.covers(needed)

    async def identify(
        self,
        scope: Scope,
        headers: Headers,
        logins: Logins,
        *,
        reading: bool = True,
        touch: bool = True,
    ) -> Caller:
        """The person behind a request, by the cookie or by being at this machine."""
        client, cookie = client_key(scope), session_cookie(headers)
        users = None if self.configured else await logins.users.exist()
        if not self.configured and users is not True:
            if (problem := self._open_problem(scope, headers)) is not None:
                raise ApiError(403, "forbidden", problem)
            if users is False:
                return Caller("local", client, role=Role.ADMIN, fresh=True, operator=True)
            # The database never answered, so there may be users. Prices can still be read.
            if not reading:
                raise ApiError(503, "unavailable", _NO_ANSWER_YET)
            return Caller("local", client, role=Role.VIEWER)
        login = await logins.find(cookie, reading=reading, touch=touch) if cookie else None
        if login is None:
            raise _unauthorized()
        proved = login.proved_at
        fresh = proved is not None and datetime.now(UTC) - proved <= self._fresh
        return Caller(
            "session",
            client,
            role=None if login.step else login.role,
            user=login.user,
            session=login.id_hash[:8],
            fresh=fresh,
            user_id=login.user_id,
            step=login.step,
            organisation_id=login.organisation_id,
            operator=login.operator and login.step is None,
        )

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
        if scheme != "https" and scope.get("scheme") in ("https", "wss"):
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
            "This app isn't set up for other computers yet, so it only answers the one it runs "
            "on. Its README says how to make the first account."
        )


def _unauthorized() -> ApiError:
    return ApiError(
        401, "unauthorized", "Log in or send a valid token.", headers={"WWW-Authenticate": "Bearer"}
    )
