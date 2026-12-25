"""Mails the evening's leads to each person who asked for them.

Off until a person turns it on for themselves. The mail goes to the address of their own account
and to no other. It is sent on the day of the list, before 22:00 in India: a list that is later than
that is only in the app. The day is marked before the mail leaves, so a crash, a second API or a
mail server that hangs can cost a message and never send one twice.

The API sends it and not the worker, because the worker's database login may read no address.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, date, datetime, time
from typing import Any

import structlog
from harness.calendar import IST
from harness_analysis.leads import Lead, LeadDay
from harness_monitoring.notify.outbox import one_line
from sqlalchemy import insert, or_, select, update

from harness_api.audit import Audit
from harness_api.auth import Logins
from harness_api.context import Caller, Role, acting_as, caller
from harness_api.db import LeadMessageChoiceRow, OrganisationRow, Sessions, UserRow
from harness_api.http import ApiError
from harness_api.leads import LeadStore
from harness_api.mail import Mail
from harness_api.tenancy import across

log = structlog.get_logger("harness_api.lead_messages")

QUIET_FROM = time(22, 0)
"""IST. It lasts until the next list."""
_LOOK_SECONDS = 60.0
_ROOM = 3500
"""Characters. ``Mail`` cuts a longer text off in the middle of a sentence."""


class LeadMessages:
    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        logins: Logins,
        leads: LeadStore,
        mail: Mail,
        *,
        synthetic: bool,
        app_url: str | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._logins = logins
        self._leads = leads
        self._mail = mail
        self._synthetic = synthetic
        self._app_url = app_url
        self._clock = clock

    # --- the caller's own choice ----------------------------------------------------------------

    async def view(self) -> dict[str, Any]:
        mine = caller().user_id
        async with self._sessions() as session:
            choice = await session.scalar(
                select(LeadMessageChoiceRow).where(LeadMessageChoiceRow.user_id == mine)
            )
            email = await session.scalar(select(UserRow.email).where(UserRow.id == mine))
        last = None
        if choice is not None and choice.last_day is not None:
            last = {"day": choice.last_day, "sent": choice.last_sent}
        return {
            "on": choice is not None and choice.enabled,
            "when_empty": choice is not None and choice.when_empty,
            "available": self._mail.on and email is not None,
            "email": email,
            "last": last,
        }

    async def choose(self, on: bool, when_empty: bool) -> None:
        who = caller()
        if not who.is_person:
            raise ApiError(403, "forbidden", "Only a person who is logged in can do this.")
        if not who.user_id:
            raise ApiError(409, "conflict", "Sign in with an account of your own first.")
        if on and not self._mail.on:
            raise ApiError(409, "conflict", "This server has no mail server to send with.")
        values = {"enabled": on, "when_empty": when_empty}
        async with self._sessions.begin() as session:
            # The audit row comes first and keeps two of these from running at once.
            await self._audit.add(session, "lead_messages.change", target=who.user, after=values)
            email = await session.scalar(select(UserRow.email).where(UserRow.id == who.user_id))
            if on and email is None:
                raise ApiError(
                    409, "conflict", "Your account has no e-mail address. Ask an admin to add it."
                )
            changed = await session.scalar(
                update(LeadMessageChoiceRow)
                .where(LeadMessageChoiceRow.user_id == who.user_id)
                .values(values)
                .returning(LeadMessageChoiceRow.user_id)
            )
            if changed is None:
                await session.execute(
                    insert(LeadMessageChoiceRow).values(user_id=who.user_id, **values)
                )

    # --- sending --------------------------------------------------------------------------------

    async def run(self) -> None:
        while True:
            try:
                await self.look()
            except Exception:  # the database may be away; the next round tries again
                log.exception("lead_messages_failed")
            await asyncio.sleep(_LOOK_SECONDS)

    async def look(self) -> int:
        """Send today's list to everyone who still waits for it. Returns how many got it."""
        now = self._clock().astimezone(IST)
        if not self._mail.on or now.time() >= QUIET_FROM:
            return 0
        saved = await self._leads.read(self._synthetic, now.date())
        if saved is None:
            return 0
        sent = 0
        # One after the other, so that mail about somebody's login never waits behind these.
        for organisation, user_id in await self._waiting(saved.list):
            if self._clock().astimezone(IST).time() >= QUIET_FROM:  # a slow mail server
                break
            with acting_as(Caller(organisation_id=organisation)):
                try:
                    sent += await self._send(user_id, saved.list)
                except Exception:  # one person's trouble must not cost the others their message
                    log.exception("lead_message_failed")
        return sent

    async def _waiting(self, found: LeadDay) -> list[tuple[str, str]]:
        query = select(LeadMessageChoiceRow.organisation_id, LeadMessageChoiceRow.user_id).where(
            *_due(found.day),
            LeadMessageChoiceRow.organisation_id.in_(
                select(OrganisationRow.id).where(OrganisationRow.suspended_at.is_(None))
            ),
        )
        if not found.leads:
            query = query.where(LeadMessageChoiceRow.when_empty)
        with across("lead_messages"):
            async with self._sessions() as session:
                return [(row.organisation_id, row.user_id) for row in await session.execute(query)]

    async def _send(self, user_id: str, found: LeadDay) -> bool:
        mine = LeadMessageChoiceRow.user_id == user_id
        async with self._sessions.begin() as session:
            user = await session.scalar(select(UserRow).where(UserRow.id == user_id))
            if user is None or user.email is None or not self._may_read(user):
                return False
            claimed = await session.scalar(
                update(LeadMessageChoiceRow)
                .where(mine, *_due(found.day))
                .values(last_day=found.day, last_sent=False)
                .returning(LeadMessageChoiceRow.user_id)
                .execution_options(synchronize_session=False)
            )
            if claimed is None:  # another API has it, or they turned it off just now
                return False
            address = user.email
        if not await self._mail.send(address, "leads", *write(found, self._app_url)):
            return False
        async with self._sessions.begin() as session:
            await session.execute(update(LeadMessageChoiceRow).where(mine).values(last_sent=True))
        return True

    def _may_read(self, user: UserRow) -> bool:
        """Whether they could open the list in the app now, and still be a trader."""
        if user.disabled_at is not None or user.must_change_password:
            return False
        if self._logins.must_have_two_step(user) and user.totp_enabled_at is None:
            return False
        return Role(user.role).covers(Role.TRADER)


def _due(day: date) -> tuple[Any, ...]:
    last = LeadMessageChoiceRow.last_day
    return LeadMessageChoiceRow.enabled, or_(last.is_(None), last < day)


def write(found: LeadDay, app_url: str | None = None) -> tuple[str, str]:
    """The subject and the text."""
    day, count = f"{found.day.day} {found.day:%B %Y}", len(found.leads)
    title = f"{count or 'No'} stock lead{'' if count == 1 else 's'} for {day}"
    top = [f"From the close of {found.day:%A}, {day}."]
    if found.synthetic:
        title = f"SAMPLE: {title}"
        top.insert(
            0, "SAMPLE: these leads come from made-up prices. They say nothing about real stocks."
        )
    if count:
        top.append("A lead is a stock worth a look. It is not an order or advice.")
    else:
        top.append("The rules found nothing worth a look.")
    blocks = [" ".join(top), *(f"Note: {one_line(issue, 200)}" for issue in found.issues[:3])]
    end = "You get this because you turned it on in Trading harness."
    if app_url:
        end = f"All of it is in the app: {app_url}\n{end}"
    room = _ROOM - len(end) - sum(len(block) + 2 for block in blocks)
    for number, lead in enumerate(found.leads):
        block = _lead(lead)
        room -= len(block) + 2
        if room < 0:
            blocks.append(f"{count - number} more in the app.")
            break
        blocks.append(block)
    return title, "\n\n".join([*blocks, end])


def _lead(lead: Lead) -> str:
    """Without the sources: their titles and links are other people's words."""
    lines = [f"{lead.rank}. {lead.instrument_id.partition(':')[2]}, close {lead.close}"]
    lines += [f"   For: {one_line(reason, 200)}" for reason in lead.reasons]
    lines += [f"   Against: {one_line(reason, 200)}" for reason in lead.against]
    lines.append(f"   Wrong if it falls under {lead.invalid_below}")
    return "\n".join(lines)
