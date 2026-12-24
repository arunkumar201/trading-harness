"""Which alerts reach one person, and how: in the app, by e-mail, and when to be quiet.

The company's inbox and targets stay as they are. A person who chose nothing sees the whole inbox
and gets no e-mail of their own. One who hides a subject no longer sees it in their inbox, but a
warning about the account and a stop of trading can't be hidden.

E-mail goes only to the address of the person's own login, once the code that was mailed to it came
back. When an admin changes the address, it has to be confirmed again. In quiet hours, in the
person's own time zone, e-mail waits. Afterwards all of it comes in one message.

``run`` works beside the sender of the company's alerts, in the one process whose turn it is. What
has to go to someone is saved in the same transaction as how far their inbox was read, so nothing
is queued twice. As with the other outside channels, a send that was cut off can come twice.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import orjson
import structlog
from harness_monitoring.db import STORAGE_ERRORS
from harness_monitoring.notify.inapp import InAppChannel, InboxItem
from harness_monitoring.notify.outbox import one_line
from harness_monitoring.notify.subjects import ALWAYS_SHOWN, SUBJECTS
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.context import Caller, acting_as, caller
from harness_api.db import AlertChoiceRow, AlertMailRow, AuditRow, Sessions, UserRow
from harness_api.http import ApiError
from harness_api.mail import Mail
from harness_api.schemas import AlertChoice, AlertChoicesRequest, AlertChoicesView, QuietTime

log = structlog.get_logger("harness_api.alerts")

STOP = "stop"
"""A stop of trading. The app shows it on every screen, so it is no message of the inbox."""
KINDS: tuple[str, ...] = (STOP, *SUBJECTS)
LOCKED = frozenset({STOP, *ALWAYS_SHOWN})
_STOPS = ("trading.halted", "account.recover")

_LOOK_SECONDS = 5.0
_CODE_LASTS = timedelta(hours=1)
_LEASE = timedelta(minutes=1)
_MOST_ATTEMPTS = 8
_PAGE = 200
_LISTED = 50
_FOOT = "\n\nChoose what comes here in the app, under Account > Your alerts."

_hidden: ContextVar[frozenset[str]] = ContextVar("hidden_alerts", default=frozenset())


def hidden_now() -> frozenset[str]:
    """What the caller doesn't want in the app, inside ``hiding``."""
    return _hidden.get()


@contextmanager
def hiding(subjects: frozenset[str]) -> Iterator[None]:
    token = _hidden.set(subjects)
    try:
        yield
    finally:
        _hidden.reset(token)


def is_quiet(row: AlertChoiceRow, now: datetime) -> bool:
    if row.quiet_from is None or row.quiet_until is None:
        return False
    start, end = time.fromisoformat(row.quiet_from), time.fromisoformat(row.quiet_until)
    at = now.astimezone(ZoneInfo(row.time_zone)).time()
    if start < end:
        return start <= at < end
    return at >= start or at < end  # over midnight


class PersonalAlerts:
    """Every call is about the caller's organisation, and all but ``run`` about the caller alone."""

    def __init__(
        self, sessions: Sessions, mail: Mail, now: Callable[[], datetime] | None = None
    ) -> None:
        self._sessions = sessions
        self._mail = mail
        self._now = now or (lambda: datetime.now(UTC))  # the real time, also on sample prices

    # --- what the person sees and changes -----------------------------------------------------

    async def view(self) -> AlertChoicesView:
        async with self._sessions() as session:
            user = await _me(session)
            row = await session.get(AlertChoiceRow, user.id)
        chosen: Mapping[str, Any] = row.choices if row else {}
        quiet = None
        if row and row.quiet_from and row.quiet_until:
            quiet = QuietTime(start=row.quiet_from, end=row.quiet_until)
        return AlertChoicesView(
            kinds=[
                AlertChoice(
                    kind=kind,  # type: ignore[arg-type]  # KINDS has the same names
                    in_app=kind in LOCKED or chosen.get(kind, {}).get("in_app", True),
                    email=chosen.get(kind, {}).get("email", False),
                )
                for kind in KINDS
            ],
            always_in_app=sorted(LOCKED),  # type: ignore[arg-type]
            quiet=quiet,
            time_zone=row.time_zone if row else "Asia/Kolkata",
            address=user.email,
            confirmed=_confirmed(row, user) is not None,
            can_mail=self._mail.on,
        )

    async def save(self, chosen: AlertChoicesRequest, newest: int) -> None:
        """``newest`` is the newest message in the inbox. Nothing up to it is mailed."""
        if any(one.kind in LOCKED and not one.in_app for one in chosen.kinds):
            raise ApiError(
                422,
                "invalid_request",
                "The app always shows that trading was stopped and warnings about the account.",
            )
        values: dict[str, Any] = {
            "choices": {
                one.kind: {"in_app": one.in_app, "email": one.email} for one in chosen.kinds
            },
            "quiet_from": chosen.quiet.start if chosen.quiet else None,
            "quiet_until": chosen.quiet.end if chosen.quiet else None,
            "time_zone": chosen.time_zone,
        }
        await self._change(values, newest)

    async def send_code(self, newest: int) -> None:
        """Mails a code to the address of the caller's login."""
        if not self._mail.on:
            raise ApiError(409, "conflict", "This server has no mail server to send with yet.")
        async with self._sessions() as session:
            user = await _me(session)
        if user.email is None:
            raise ApiError(
                409, "conflict", "Your account has no e-mail address. An admin can add one."
            )
        code = secrets.token_hex(5).upper()
        await self._change(
            {
                "code_hash": _hash(code, user.email),
                "code_until": self._now() + _CODE_LASTS,
            },
            newest,
        )
        sent = await self._mail.send(
            user.email,
            "alert_code",
            "Confirm this address for your alerts",
            f"{user.name} asked for their alerts to come here. If that was you, type this code in "
            f"the app: {code}\n\nIt works for an hour. If it wasn't you, do nothing. No alert will "
            "come.",
        )
        if not sent:
            raise ApiError(409, "conflict", "The mail server didn't take the message. Try again.")

    async def confirm(self, code: str) -> None:
        async with self._sessions.begin() as session:
            user = await _me(session)
            row = await session.get(AlertChoiceRow, user.id)
            if _confirmed(row, user) is not None:
                return
            given = _hash("".join(code.split()).upper(), user.email or "")
            if (
                row is None
                or row.code_hash is None
                or row.code_until is None
                or row.code_until < self._now()
                or not hmac.compare_digest(row.code_hash, given)
            ):
                raise ApiError(409, "conflict", "That isn't the code of the newest mail.")
            await session.execute(
                update(AlertChoiceRow)
                .where(AlertChoiceRow.owner == user.id)
                .values(confirmed_email=user.email, code_hash=None, code_until=None)
            )

    async def hidden(self) -> frozenset[str]:
        """The subjects that the caller doesn't want in the app."""
        if not (owner := caller().user_id):
            return frozenset()
        try:
            async with self._sessions() as session:
                row = await session.get(AlertChoiceRow, owner)
        except SQLAlchemyError as error:  # rather too many than none
            log.warning("alert_choices_unreadable", error=type(error).__name__)
            return frozenset()
        if row is None:
            return frozenset()
        return frozenset(k for k, on in row.choices.items() if not on["in_app"]) - LOCKED

    async def _change(self, values: dict[str, Any], newest: int) -> None:
        values["updated_at"] = datetime.now(UTC)
        first = {"choices": {}, "time_zone": "Asia/Kolkata"} | {
            "inbox_seen": newest,
            "stops_seen_at": datetime.now(UTC),
        }
        try:
            async with self._sessions.begin() as session:
                owner = (await _me(session)).id
                found = await session.scalar(
                    update(AlertChoiceRow)
                    .where(AlertChoiceRow.owner == owner)
                    .values(**values)
                    .returning(AlertChoiceRow.owner)
                )
                if found is None:
                    await session.execute(
                        insert(AlertChoiceRow).values(owner=owner, **first | values)
                    )
        except IntegrityError:  # the first change came from two computers at one moment
            raise ApiError(409, "conflict", "This was just changed elsewhere.") from None

    # --- sending --------------------------------------------------------------------------------

    async def run(self, organisation: str, inbox: InAppChannel) -> None:
        """Until it is cancelled."""
        with acting_as(Caller(organisation_id=organisation)):
            while True:
                try:
                    await self.pass_on(inbox)
                except (SQLAlchemyError, *STORAGE_ERRORS) as error:  # the next round tries again
                    log.warning("personal_alerts_wait", error=type(error).__name__)
                except Exception:
                    log.exception("personal_alerts_failed")
                await asyncio.sleep(_LOOK_SECONDS)

    async def pass_on(self, inbox: InAppChannel) -> None:
        """Queue what is new for each person, then send what is due."""
        async with self._sessions() as session:
            found = await session.execute(
                select(AlertChoiceRow, UserRow).join(UserRow, UserRow.id == AlertChoiceRow.owner)
            )
            people = [(row, user) for row, user in found.tuples()]
        if not people:
            return
        await self._collect([(row, _wanted(row, user)) for row, user in people], inbox)
        for row, user in people:
            await self._send_due(row, user)

    async def _collect(
        self, people: Sequence[tuple[AlertChoiceRow, Collection[str]]], inbox: InAppChannel
    ) -> None:
        since = min(row.inbox_seen for row, _ in people)
        items = await asyncio.to_thread(inbox.after, since, limit=_PAGE)
        async with self._sessions() as session:
            stops = await _stops(session, min(row.stops_seen_at for row, _ in people))
        for row, wanted in people:
            new = [item for item in items if item.seq > row.inbox_seen]
            stopped = [stop for stop in stops if stop.at > row.stops_seen_at]
            if not new and not stopped:
                continue
            mails = [_of_item(item) for item in new if item.subject in wanted]
            if STOP in wanted:
                mails += [_of_stop(stop) for stop in stopped if _newly_stopped(stop)]
            async with self._sessions.begin() as session:
                moved = await session.scalar(
                    update(AlertChoiceRow)
                    .where(
                        AlertChoiceRow.owner == row.owner,
                        AlertChoiceRow.inbox_seen == row.inbox_seen,
                        AlertChoiceRow.stops_seen_at == row.stops_seen_at,
                    )
                    .values(
                        inbox_seen=max([row.inbox_seen, *(item.seq for item in new)]),
                        stops_seen_at=max([row.stops_seen_at, *(stop.at for stop in stopped)]),
                    )
                    .returning(AlertChoiceRow.owner)
                )
                if moved is not None and mails:  # else another process was faster
                    due = {"owner": row.owner, "next_at": self._now(), "attempts": 0, "held": False}
                    await session.execute(insert(AlertMailRow), [mail | due for mail in mails])

    async def _send_due(self, row: AlertChoiceRow, user: UserRow) -> None:
        mine = AlertMailRow.owner == row.owner
        wanted, now = _wanted(row, user), self._now()
        async with self._sessions.begin() as session:
            if not await session.scalar(select(func.count()).select_from(AlertMailRow).where(mine)):
                return
            # Chosen otherwise, or an address that is no longer confirmed, since it was queued.
            dropped = AlertMailRow.kind.not_in(wanted)
            await session.execute(delete(AlertMailRow).where(mine, dropped))
            if is_quiet(row, now):
                await session.execute(update(AlertMailRow).where(mine).values(held=True))
                return
            claimed = list(
                await session.scalars(
                    update(AlertMailRow)
                    .where(mine, AlertMailRow.next_at <= now)
                    .values(next_at=now + _LEASE, attempts=AlertMailRow.attempts + 1)
                    .returning(AlertMailRow)
                )
            )
        if not claimed or user.email is None:
            return
        claimed.sort(key=lambda mail: (mail.at, mail.source))
        subject, text = _message(claimed, ZoneInfo(row.time_zone))
        sent = await self._mail.send(user.email, "alert", subject, text, most=20_000)
        these = AlertMailRow.source.in_([mail.source for mail in claimed])
        async with self._sessions.begin() as session:
            if sent:
                await session.execute(delete(AlertMailRow).where(mine, these))
                return
            tries = claimed[0].attempts
            again = now + min(timedelta(seconds=5 * 2**tries), timedelta(minutes=5))
            await session.execute(
                delete(AlertMailRow).where(mine, these, AlertMailRow.attempts >= _MOST_ATTEMPTS)
            )
            await session.execute(update(AlertMailRow).where(mine, these).values(next_at=again))


async def _me(session: AsyncSession) -> UserRow:
    who = caller()
    user = await session.get(UserRow, who.user_id) if who.user_id else None
    if user is None:
        raise ApiError(
            409,
            "conflict",
            "This is for someone with an account of their own. You see every alert in the app.",
        )
    return user


def _confirmed(row: AlertChoiceRow | None, user: UserRow) -> str | None:
    """The address that alerts may go to."""
    if row is None or user.email is None or row.confirmed_email != user.email:
        return None
    return user.email


def _wanted(row: AlertChoiceRow, user: UserRow) -> frozenset[str]:
    """What to mail to this person now."""
    if _confirmed(row, user) is None or user.disabled_at is not None:
        return frozenset()
    return frozenset(kind for kind, on in row.choices.items() if on["email"])


def _hash(code: str, address: str) -> str:
    """Bound to the address, so a code never confirms another one. 40 random bits for an hour,
    behind a limit on tries, so a plain hash is enough."""
    return hashlib.sha256(f"{code}:{address}".encode()).hexdigest()


async def _stops(session: AsyncSession, after: datetime) -> Sequence[AuditRow]:
    """From the activity log, which has every stop: by a person, a command, a file or a check."""
    rows = await session.scalars(
        select(AuditRow)
        .where(AuditRow.at > after, AuditRow.action.in_(_STOPS))
        .order_by(AuditRow.seq)
        .limit(_PAGE)
    )
    return list(rows)


def _newly_stopped(row: AuditRow) -> bool:
    """Stopping again what is stopped already is no news."""
    was, now = (orjson.loads(text or "{}").get("trading_state") for text in (row.before, row.after))
    return bool(now == "HALTED" != was)


def _of_item(item: InboxItem) -> dict[str, Any]:
    message = item.notification
    return {
        "source": f"inbox:{item.seq}",
        "kind": item.subject,
        "title": message.title,
        "body": message.body,
        "at": message.created_at,
    }


def _of_stop(row: AuditRow) -> dict[str, Any]:
    return {
        "source": f"stop:{row.seq}",
        "kind": STOP,
        "title": "Paper trading was stopped",
        "body": row.reason or "",
        "at": row.at,
    }


def _message(mails: Sequence[AlertMailRow], zone: ZoneInfo) -> tuple[str, str]:
    def when(mail: AlertMailRow) -> str:
        return f"{mail.at.astimezone(zone):%d %b %Y, %H:%M %Z}"

    held = any(mail.held for mail in mails)
    why = "This waited for the end of your quiet hours.\n\n" if held else ""
    if len(mails) == 1:
        [mail] = mails
        return mail.title, f"{why}{mail.title}\n{when(mail)}\n\n{mail.body}{_FOOT}"
    if held:
        why = "These waited for the end of your quiet hours.\n\n"
    # The newest ones if there are too many. A stop of trading is never among those left out.
    stops = [mail for mail in mails if mail.kind == STOP][-_LISTED:]
    others = [mail for mail in mails if mail.kind != STOP]
    room = _LISTED - len(stops)
    listed = sorted([*stops, *others[len(others) - min(room, len(others)) :]], key=lambda m: m.at)
    lines = [f"{when(mail)}: {one_line(mail.title, 200)}" for mail in listed]
    if (more := len(mails) - len(listed)) > 0:
        lines.append(f"And {more} more, which are in the app.")
    title = f"{len(mails)} alerts" + (" from your quiet hours" if held else "")
    return title, why + "\n".join(lines) + _FOOT
