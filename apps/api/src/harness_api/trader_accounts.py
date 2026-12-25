"""Which paper accounts there are, and whose each one is.

A company has one account that everyone shares, until an admin gives each trader one of their own.
Then a person who may trade uses theirs, and everyone else (a viewer, a script, whoever signs in
with the password from the settings) the shared one. Whose account it is comes from who is signed
in and from the rows here, and never from anything in a request.
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime
from typing import Any, NamedTuple

from sqlalchemy import ColumnElement, Select, insert, literal, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.context import FIRST_ORGANISATION, Role, caller
from harness_api.db import (
    AuditRow,
    CompanyPaperRow,
    OrderDraftRow,
    OrganisationRow,
    Sessions,
    TraderAccountRow,
    UserRow,
)
from harness_api.http import ApiError
from harness_api.tenancy import across, current_organisation

_OWN = re.compile(r"org-[^-]+-[0-9a-f]{12}-.+")


class AccountKey(NamedTuple):
    organisation: str
    own: str = ""
    """``TraderAccountRow.id``. Empty for the account that the company shares."""
    owner: str = ""
    """The id of the user who trades in it."""


def account_id_of(organisation: str, prices: str, own: str = "") -> str:
    """Demo and real prices never share an account, and neither do two organisations or two traders.

    Ids of orders and events are worked out from it, so it never changes.
    """
    if own:
        return f"{_prefix(organisation)}{own}-{prices}"
    return (
        f"default-{prices}"
        if organisation == FIRST_ORGANISATION
        else f"{_prefix(organisation)}{prices}"
    )


def _prefix(organisation: str) -> str:
    return f"org-{organisation}-"


def organisation_of(account_id: str) -> str:
    kind, _, rest = account_id.partition("-")
    return rest.partition("-")[0] if kind == "org" else FIRST_ORGANISATION


def is_own(account_id: str) -> bool:
    """Whether it is one trader's, and not the one that a company shares."""
    return _OWN.fullmatch(account_id) is not None


def closed(account_id: Any, prices: str) -> ColumnElement[bool]:
    """Whether the owner of this account has left."""
    row = TraderAccountRow
    theirs = literal(_prefix(current_organisation())) + row.id + literal(f"-{prices}")
    return select(row.id).where(row.closed_at.is_not(None), account_id == theirs).exists()


def of_a_colleague() -> ColumnElement[bool]:
    """Rows of the activity log about an account that is another trader's, whoever did it, and
    about a draft for one."""
    row, draft = TraderAccountRow, OrderDraftRow
    theirs = literal(_prefix(current_organisation())) + row.id + literal("-%")
    drafted = select(draft.id).where(draft.id == AuditRow.target, draft.account_id.like(theirs))
    named = or_(AuditRow.target.like(theirs), drafted.exists())
    return select(row.id).where(row.owner_id != caller().user_id, named).exists()


async def open_missing(session: AsyncSession) -> None:
    """Give an account to each person who may trade and has none, where the company wants that.

    Call it after the audit row of the change that made it needed. The lock that comes with that
    row puts such changes in line, so nobody is missed.
    """
    if not await session.scalar(select(CompanyPaperRow.own_accounts)):
        return
    has_one = select(TraderAccountRow.id).where(TraderAccountRow.owner_id == UserRow.id).exists()
    people = await session.scalars(
        select(UserRow.id).where(
            UserRow.role != Role.VIEWER.value, UserRow.disabled_at.is_(None), ~has_one
        )
    )
    made = [
        {"id": secrets.token_hex(6), "owner_id": user_id, "created_at": datetime.now(UTC)}
        for user_id in people
    ]
    if made:
        await session.execute(insert(TraderAccountRow), made)


async def close_account_of(session: AsyncSession, user_id: str) -> None:
    """Its owner leaves. It stays as it is: nobody trades in it, and no order in it fills."""
    await session.execute(
        update(TraderAccountRow)
        .where(TraderAccountRow.owner_id == user_id, TraderAccountRow.closed_at.is_(None))
        .values(closed_at=datetime.now(UTC))
    )


class TraderAccounts:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def mine(self) -> AccountKey:
        """The one that the caller trades in and reads."""
        who = caller()
        shared = AccountKey(who.organisation_id)
        if not who.user_id:
            return shared
        mine = select(TraderAccountRow.id).where(
            TraderAccountRow.owner_id == who.user_id, TraderAccountRow.closed_at.is_(None)
        )
        async with self._sessions() as session:
            found = await session.execute(
                select(CompanyPaperRow.own_accounts, mine.scalar_subquery())
            )
            own_accounts, own = found.one_or_none() or (False, None)
        if not own_accounts:
            return shared
        if own is not None:
            return AccountKey(who.organisation_id, own, who.user_id)
        if who.role is not None and who.role.covers(Role.TRADER):
            # Never the shared one instead: these orders would be in the wrong account.
            raise ApiError(503, "unavailable", "You have no practice account yet. Try again soon.")
        return shared

    async def ours(self) -> list[AccountKey]:
        """Those of the caller's company that trade now, the shared one first."""
        organisation = current_organisation()
        async with self._sessions() as session:
            own = await session.execute(_open_ones())
            return [AccountKey(organisation), *map(AccountKey._make, own)]

    async def running(self) -> list[AccountKey]:
        """The same for every company that isn't suspended."""
        with across("paper"):
            async with self._sessions() as session:
                active = OrganisationRow.suspended_at.is_(None)
                shared = await session.scalars(select(OrganisationRow.id).where(active))
                own = await session.execute(
                    _open_ones()
                    .join(OrganisationRow, OrganisationRow.id == TraderAccountRow.organisation_id)
                    .where(active)
                )
                return [*map(AccountKey, shared), *map(AccountKey._make, own)]


def _open_ones() -> Select[str, str, str]:
    row, company = TraderAccountRow, CompanyPaperRow
    return (
        select(row.organisation_id, row.id, row.owner_id)
        .join(company, company.organisation_id == row.organisation_id)
        .where(company.own_accounts, row.closed_at.is_(None))
        .order_by(row.created_at, row.id)
    )
