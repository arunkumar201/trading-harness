"""The first steps in the app. Each one is done when the app's own data says so, never by a tick."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import ColumnElement, delete, exists, func, insert, select
from sqlalchemy.exc import IntegrityError

from harness_api.audit import done_by
from harness_api.context import FIRST_ORGANISATION, Caller, Role
from harness_api.db import (
    AuditRow,
    BacktestRow,
    ConversationRow,
    GuideRow,
    Sessions,
    UserRow,
    WatchlistRow,
)
from harness_api.organisations import SETTINGS_CHANGED
from harness_api.schemas import GuideKey, GuideStep, GuideView


def owner_key(who: Caller) -> str:
    """As layouts and watchlists name a person: by id, and empty for the owner's own login."""
    return who.user_id


class Guide:
    def __init__(self, sessions: Sessions, *, real_prices: bool, ai_model: bool) -> None:
        self._sessions = sessions
        self._real_prices = real_prices
        self._ai_model = ai_model

    async def view(self, who: Caller) -> GuideView:
        role = who.role or Role.VIEWER
        mine: dict[GuideKey, ColumnElement[bool]] = {}
        if who.user_id:
            mine["two_step"] = exists().where(
                UserRow.id == who.user_id, UserRow.totp_enabled_at.is_not(None)
            )
        mine["watchlist"] = exists().where(WatchlistRow.owner == owner_key(who))
        if role.covers(Role.TRADER):
            mine["question"] = exists().where(ConversationRow.owner_id == who.owner)
            mine["backtest"] = exists().where(BacktestRow.owner_id == who.owner)
            mine["order"] = exists().where(
                done_by(who.user), AuditRow.action.in_(("order.place", "draft.confirm"))
            )
        everyone: dict[GuideKey, ColumnElement[bool]] = {}
        if role is Role.ADMIN:
            on = UserRow.disabled_at.is_(None)
            admin = UserRow.role == Role.ADMIN.value
            people = select(func.count()).select_from(UserRow).where(on).scalar_subquery()
            # Only the first organisation can be used with the owner's password, without an account.
            if who.organisation_id == FIRST_ORGANISATION:
                everyone["admin"] = exists().where(on, admin)
            everyone |= {
                "company": exists().where(AuditRow.action == SETTINGS_CHANGED),
                "admins_two_step": exists().where(on, admin)
                & ~exists().where(on, admin, UserRow.totp_enabled_at.is_(None)),
                "people": people >= 2,
                "limits": exists().where(AuditRow.action == "limits.change"),
            }
        columns = [test.label(name) for name, test in (mine | everyone).items()]
        async with self._sessions() as session:
            found = (await session.execute(select(*columns))).one()._mapping
            hidden = await session.scalar(
                select(GuideRow.owner).where(GuideRow.owner == owner_key(who))
            )
        workspace = [GuideStep(key=name, done=bool(found[name])) for name in everyone]
        # Settings of the server, which the admin of a later organisation can't reach.
        if role is Role.ADMIN and who.organisation_id == FIRST_ORGANISATION:
            workspace += [
                GuideStep(key="prices", done=self._real_prices),
                GuideStep(key="model", done=self._ai_model),
            ]
        return GuideView(
            hidden=hidden is not None,
            workspace=workspace,
            you=[GuideStep(key=name, done=bool(found[name])) for name in mine],
        )

    async def hide(self, who: Caller, hidden: bool) -> None:
        owner = owner_key(who)
        try:
            async with self._sessions.begin() as session:
                await session.execute(delete(GuideRow).where(GuideRow.owner == owner))
                if hidden:
                    await session.execute(
                        insert(GuideRow).values(owner=owner, hidden_at=datetime.now(UTC))
                    )
        except IntegrityError:  # closed on two computers at one moment
            pass
