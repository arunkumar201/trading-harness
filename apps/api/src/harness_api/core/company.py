"""What holds for every paper account of a company: its limits, its stop, and the total of all.

A company gets its row in ``company_paper`` when an admin first gives its traders accounts of their
own. The row starts with the limits and the trading state of the shared account. From then on it
decides both, and each account follows it in the very transaction that changes the account
(``PaperService``). So a stop holds for the next order of everyone, also in an account that isn't
open yet or can't be reached now. It also holds for one that comes back after trading was started
again: ``missed_stop`` of its row has its waiting orders cancelled. An account can be stricter than
its company, such as after a loss of its own, and never freer.

Without a row, the shared account decides for itself, as it always did.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal
from typing import Any, NamedTuple, cast

import structlog
from harness.money import PAISE
from harness.paper import AccountUse, CompanyRules, TradingState
from harness.risk import CompanyTotals, RiskLimits
from harness.risk.state import Actor, ActorKind, require_allowed
from harness.tools import ToolError
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.auth.roles import check_fresh_login, check_role
from harness_api.context import Caller, Role, caller
from harness_api.db import CompanyPaperRow, PaperAccountRow, Sessions, TraderAccountRow
from harness_api.http import ApiError
from harness_api.tenancy import current_organisation
from harness_api.trader_accounts import closed, is_own, open_missing

log = structlog.get_logger("harness_api.core")

# Ten accounts of the usual size, all invested, and ten at their own daily loss limit.
MAX_AT_STAKE = Decimal("10000000.00")
MAX_DAY_LOSS = Decimal("300000.00")
_MISSED = "Your company stopped all paper trading, and this account hears of it only now."
TARGET = "company"
"""What the activity log names for a change that is for every account of the company."""
_LOCK = 7_203_115


@dataclass(frozen=True, slots=True)
class PaperSettings:
    """What an admin chooses for the paper accounts of the company."""

    own_accounts: bool = False
    max_at_stake: Decimal = MAX_AT_STAKE
    max_day_loss: Decimal = MAX_DAY_LOSS

    @classmethod
    def of(cls, row: CompanyPaperRow) -> PaperSettings:
        return cls(row.own_accounts, _rupees(row.max_at_stake), _rupees(row.max_day_loss))


class Standing(NamedTuple):
    """Where the shared account is when its company gets a row."""

    limits: RiskLimits
    state: TradingState
    reason: str


async def hold(session: AsyncSession) -> None:
    """Let no other paper account of the caller's company change until this transaction ends.

    So two orders can't both pass the company's total, and none passes a stop. Call it before
    anything is read. The lock is the database's, because several processes may write accounts.
    """
    if session.get_bind().dialect.name == "postgresql":
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:lock, hashtext(:organisation))"),
            {"lock": _LOCK, "organisation": current_organisation()},
        )
    else:  # SQLite lets one transaction write at a time, from its first write on
        await session.execute(
            update(CompanyPaperRow).values(own_accounts=CompanyPaperRow.own_accounts)
        )


async def rules(
    session: AsyncSession, account_id: str, own: str, prices: str
) -> CompanyRules | None:
    """What this account has to follow now. None where the shared account decides for itself."""
    each = PaperAccountRow
    others = (
        each.id != account_id,
        each.id.endswith(f"-{prices}", autoescape=True),
        ~closed(each.id, prices),
    )
    newest = select(func.max(each.day)).where(*others).correlate(None).scalar_subquery()
    lost = select(func.sum(each.day_loss)).where(*others, each.day == newest)
    found = (
        await session.execute(
            select(
                CompanyPaperRow,
                select(func.sum(each.at_stake)).where(*others).scalar_subquery(),
                newest,
                lost.scalar_subquery(),
                select(TraderAccountRow.id)
                .where(TraderAccountRow.id == own, TraderAccountRow.closed_at.is_(None))
                .exists(),
                select(each.missed_stop).where(each.id == account_id).scalar_subquery(),
            )
        )
    ).one_or_none()
    if found is None:
        return None
    row, at_stake, day, loss, is_open, missed = found
    if own and not (row.own_accounts and is_open):
        raise ApiError(409, "conflict", "This practice account is closed. Nothing was changed.")
    state, reason = cast("TradingState", row.state), row.state_reason
    if missed and state == "REDUCING":  # a trader may do that after a stop, for their own account
        state, reason = "HALTED", _MISSED
    return CompanyRules(
        limits=RiskLimits.model_validate(row.limits),
        limits_by=row.limits_by,
        limits_reason=row.limits_reason,
        state=state,
        state_reason=reason,
        state_by=Actor(ActorKind(row.state_by["kind"]), row.state_by["id"]),
        totals=CompanyTotals(
            at_stake=_rupees(at_stake or 0),
            day=day,
            loss=_rupees(loss or 0),
            max_at_stake=_rupees(row.max_at_stake),
            max_loss=_rupees(row.max_day_loss),
        )
        if row.own_accounts
        else None,
        missed_stop=bool(missed),
    )


async def may_use_shared(session: AsyncSession, now: CompanyRules | None) -> None:
    """Refuse a change of the shared account by someone who got an account of their own while their
    request was on its way."""
    row, user = TraderAccountRow, caller().user_id
    if now is None or now.totals is None or not user:
        return
    own = select(row.id).where(row.owner_id == user, row.closed_at.is_(None))
    if await session.scalar(own) is not None:
        raise ApiError(
            409,
            "conflict",
            "You have a practice account of your own since just now. Nothing was changed.",
        )


def figures(use: AccountUse) -> dict[str, date | int]:
    """The columns of ``paper_accounts`` that the total is made of."""
    return {"day": use.day, "at_stake": paise(use.at_stake), "day_loss": paise(use.loss)}


def paise(amount: Decimal) -> int:
    return int((amount / PAISE).to_integral_value(ROUND_CEILING))


def _rupees(amount: int | Decimal) -> Decimal:  # PostgreSQL adds whole numbers up to a decimal
    return Decimal(amount) * PAISE


def check_may_set(who: Caller, state: TradingState) -> None:
    """Any trader but the chat can stop. Allowing more needs a person who just logged in, and
    starting again needs an admin."""
    if state == "ACTIVE":
        check_role(who, Role.ADMIN)
    if state != "HALTED":
        check_fresh_login(who)


class Company:
    """Changes of what holds for all accounts. The first two say whether every account of the
    company has to do the same now. If not, only that of the caller does: where there is no row, it
    is the shared one, and otherwise the others follow by themselves."""

    def __init__(self, sessions: Sessions, audit: Audit) -> None:
        self._sessions = sessions
        self._audit = audit

    async def settings(self) -> PaperSettings:
        async with self._sessions() as session:
            row = await session.scalar(select(CompanyPaperRow))
        return PaperSettings() if row is None else PaperSettings.of(row)

    async def choose(
        self, wanted: PaperSettings, shared: Callable[[AsyncSession], Awaitable[Standing]]
    ) -> None:
        """Nobody's account is changed. Accounts that aren't used any more wait as they are."""
        who = caller()
        check_role(who, Role.ADMIN)
        check_fresh_login(who)
        async with self._sessions.begin() as session:
            row = await _held(session)
            before = PaperSettings() if row is None else PaperSettings.of(row)
            if wanted == before:
                return
            await self._audit.add(
                session,
                "limits.company",
                target=TARGET,
                before=asdict(before),
                after=asdict(wanted),
            )
            values = {
                "own_accounts": wanted.own_accounts,
                "max_at_stake": paise(wanted.max_at_stake),
                "max_day_loss": paise(wanted.max_day_loss),
            }
            if row is not None:
                await _set(session, **values)
            else:
                now = await shared(session)
                await session.execute(
                    insert(CompanyPaperRow).values(
                        **values,
                        limits=now.limits.to_state(),
                        limits_by=who.actor,
                        limits_reason="The limits of the shared account.",
                        state=now.state,
                        state_reason=now.reason,
                        state_by=who.as_actor.to_state(),
                    )
                )
            await open_missing(session)

    async def set_state(self, state: TradingState, reason: str) -> bool:
        who, why = caller(), reason.strip()
        check_may_set(who, state)
        if not why:
            raise ToolError("A change of the trading state needs a reason.")
        async with self._sessions.begin() as session:
            row = await _held(session)
            if row is None:
                return False
            require_allowed(cast("TradingState", row.state), state, who.as_actor)
            await self._audit.add(
                session,
                f"trading.{state.lower()}",
                target=TARGET,
                before={"trading_state": row.state, "trading_state_reason": row.state_reason},
                after={"trading_state": state, "trading_state_reason": why},
                reason=why,
            )
            await _set(session, state=state, state_reason=why, state_by=who.as_actor.to_state())
            if state == "HALTED":
                await session.execute(update(PaperAccountRow).values(missed_stop=True))
        # A trader may let their own account sell again, and not one that stopped at a loss of its
        # own. For the others this only makes it stricter.
        return state != "REDUCING" or who.role is Role.ADMIN

    async def set_limits(self, limits: RiskLimits, reason: str) -> bool:
        """``limits.version`` is the version that was edited."""
        who = caller()
        check_role(who, Role.ADMIN)
        check_fresh_login(who)
        async with self._sessions.begin() as session:
            row = await _held(session)
            if row is None:
                return False
            before = RiskLimits.model_validate(row.limits)
            if limits.model_copy(update={"version": before.version}) == before:
                return True  # a repeat changes nothing
            check_newest(limits, before)
            after = limits.model_copy(update={"version": before.version + 1})
            await self._audit.add(
                session,
                "limits.change",
                target=TARGET,
                before={"limits": before.to_state()},
                after={"limits": after.to_state()},
                reason=reason,
                limits_version=after.version,
            )
            await _set(session, limits=after.to_state(), limits_by=who.actor, limits_reason=reason)
        return True


async def stop_too(
    session: AsyncSession, account_id: str, now: CompanyRules, reason: str | None
) -> None:
    """The stop of one account, in its transaction. For a person's, the company usually stopped just
    before. But its row may be newer than that, and then nobody else would hear of the stop.

    The server stops each account that is open. The shared one always is, and tells the others."""
    who = caller()
    if who.kind == "system":
        if is_own(account_id):
            return
    elif now.state != "HALTED":
        by = who.as_actor.to_state()
        await _set(session, state="HALTED", state_reason=reason or "Stopped.", state_by=by)
    else:
        return
    others = PaperAccountRow.id != account_id
    await session.execute(update(PaperAccountRow).where(others).values(missed_stop=True))


def check_newest(limits: RiskLimits, now: RiskLimits) -> None:
    if limits.version != now.version:
        raise ApiError(
            409,
            "conflict",
            f"The limits changed meanwhile and are at version {now.version}. Load them again.",
        )


async def _held(session: AsyncSession) -> CompanyPaperRow | None:
    await hold(session)
    row: CompanyPaperRow | None = await session.scalar(select(CompanyPaperRow))
    return row


async def _set(session: AsyncSession, **values: Any) -> None:
    await session.execute(update(CompanyPaperRow).values(**values))


async def everywhere[R](mine: Awaitable[R], others: Iterable[Awaitable[Any]]) -> R:
    """The answer of the caller's own account, once every other one has done the same.

    One that refuses, such as after a loss of its own, or that isn't open, doesn't hold up the
    others. It follows the company's row before it does anything else.
    """
    rest = asyncio.gather(*others, return_exceptions=True)
    try:
        return await mine
    finally:
        for error in await rest:
            if isinstance(error, BaseException):
                name = type(error).__name__
                log.warning("account_did_not_follow", error=name, detail=str(error))
