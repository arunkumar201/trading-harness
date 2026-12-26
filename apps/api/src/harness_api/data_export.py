"""Downloads of what the app holds: your own data, or what your organisation shares.

Whose rows a query finds is decided in ``tenancy``, so each download holds one organisation, and
the public prices, news and forecasts that every organisation sees.

Two more rules decide what goes in. A secret never does: no password hash, authenticator secret,
recovery code or session key. And nobody gets another person's private work: chats, backtests,
research, goals and order drafts are only in the download of whoever made them, for an admin too.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from harness.calendar import IST
from harness.tools import ToolError
from harness_research.store import runs as research
from sqlalchemy import Select, func, select
from starlette.responses import StreamingResponse

from harness_api.archive import Archive
from harness_api.audit import Audit, actor_of, concerns, orders_of, user_of
from harness_api.auth import two_step
from harness_api.auth.account import public_id
from harness_api.context import OWNER, Caller
from harness_api.db import (
    AccountRow,
    AiUsageRow,
    AssistantMemoryRow,
    AssistantSettingsRow,
    AssistantSkillRow,
    AuditRow,
    BacktestRow,
    Base,
    BrokerConnectionRow,
    ChatAttachmentRow,
    CompanyPaperRow,
    ConversationRow,
    CustomerLimitRow,
    DailyPriceDayRow,
    DomainEventRow,
    FillRow,
    ForecastRow,
    GoalRow,
    GoalRunRow,
    IdeaBriefRow,
    JobRow,
    LayoutRow,
    LedgerEntryRow,
    LedgerLineRow,
    LoginSessionRow,
    McpKeyRow,
    MessageRow,
    ModelRow,
    OrderDraftRow,
    OrderEventRow,
    OrderRow,
    PaperAccountRow,
    PaperOrderRow,
    PositionRow,
    RiskLimitsRow,
    Sessions,
    SubscriptionRow,
    TraderAccountRow,
    UsageRow,
    UserRow,
    WatchlistRow,
    WorkspaceRow,
    WorldEventImpactRow,
    WorldEventRow,
)
from harness_api.http import ApiError
from harness_api.runner import ToolRunner
from harness_api.tenancy import current_organisation
from harness_api.vibe_factors.settings import KIND as FACTOR_TEST

Kind = Literal["user", "owner", "local"]

# Of one paper account, by the column that names it.
_OF_ACCOUNT: Sequence[tuple[str, type[Base], Any]] = (
    ("paper/account_now.json", PaperAccountRow, PaperAccountRow.id),
    ("paper/order_history.json", PaperOrderRow, PaperOrderRow.account_id),
    ("paper/account_events.json", DomainEventRow, DomainEventRow.account_id),
)

# What everyone in an organisation shares. Prices are left out: they belong to their source.
_SHARED: Sequence[tuple[str, type[Base]]] = (
    ("paper/account_now.json", PaperAccountRow),
    ("paper/accounts.json", AccountRow),
    ("paper/orders.json", OrderRow),
    ("paper/order_events.json", OrderEventRow),
    ("paper/fills.json", FillRow),
    ("paper/ledger_entries.json", LedgerEntryRow),
    ("paper/ledger_lines.json", LedgerLineRow),
    ("paper/positions.json", PositionRow),
    ("paper/risk_limits.json", RiskLimitsRow),
    ("paper/order_history.json", PaperOrderRow),
    ("paper/account_events.json", DomainEventRow),
    ("paper/company_rules.json", CompanyPaperRow),
    ("plan/plan.json", SubscriptionRow),
    ("plan/usage.json", UsageRow),
    ("plan/ai_usage.json", AiUsageRow),
    ("plan/own_limits.json", CustomerLimitRow),
    ("research/models.json", ModelRow),
    ("research/forecasts.json", ForecastRow),
    ("research/news.json", WorldEventRow),
    ("research/news_impacts.json", WorldEventImpactRow),
    ("research/price_days.json", DailyPriceDayRow),
    ("research/idea_briefs.json", IdeaBriefRow),
)

_OWN_README = """Your data from Trading harness
Made {at} IST for {who}.

profile.json        your login: name, e-mail address, role and dates
sessions.json       where you are signed in now
watchlist.json      the stocks you watch
workspace.json      your other watchlists, saved screens, and how you arranged the workspace
assistant.json      your instructions and limits for the assistant
skills.json         the skills you wrote for the assistant
memory.json         the facts you let the assistant remember
layouts.json        the screens you saved
chats.json          your conversations with the assistant, every message
files/              the files that you added to those conversations
backtests.json      your finished backtests, with their full reports
factor_tests.json   your tests in the factor lab and their results
research.json       your research runs and their reports
order_drafts.json   orders that the chat prepared for you
paper/              your own practice account, if your workspace gives each trader one.
                    account_now.json has its cash, holdings, fills, limits and waiting orders,
                    order_history.json has every order, and account_events.json has all that
                    happened in it
goals.json          the goals you set, with the report of every run
brokers.json        the brokers you connected, without their login tokens
assistant_keys.json the keys you made for your own assistant, without the keys themselves
activity.json       what the activity log says about you: sign-ins, orders and changes

Times are in UTC. Each file is JSON, which opens in a text editor and can be read by other programs.

Not in here: your password and your two-step sign-in secrets, because a file is no safe place for
them. The alerts, and a paper account that everyone in the workspace shares, are not listed as
yours. Settings that only this browser keeps, such as colours, never reached the server.
"""

_ALL_README = """Data of your organisation in Trading harness
Made {at} IST for {who}.

users.json          everyone with an account, their e-mail address, role and dates
activity_log.json   the whole activity log, each entry with its hash
activity_head.json  the number and hash of the newest entry in it
paper/              the paper accounts, also those of people who left. account_now.json has the
                    cash, holdings, fills, limits and waiting orders of each, and order_history.json
                    has every order. whose.json says who has which account, by the letters and
                    digits in the middle of its id: one that isn't in there is shared by everyone.
                    company_rules.json has what holds for all of them. The other files list the
                    same as tables, and some are empty where the app runs without a separate order
                    process
plan/               the plan of the workspace and what was used of it each month, with
                    what each call of an AI model cost
research/           forecast models, forecasts, news with the stocks it bears on, price days and
                    the evening briefs on the leads
alerts.json         price and indicator alerts, at most the newest 200
private.json        how many private items each person has, not what is in them

Times are in UTC. Amounts are text, so that no digit is lost. Each file is JSON.

An account whose id ends in -synthetic traded at made-up sample prices. Forecasts made from sample
prices have "is_sample": true.

The activity log is a copy. Making this file changed nothing in the log but added one entry that
says so. Each entry holds the hash of the one before it, so a change to an older entry shows. On a
server with several customers the numbers have gaps, where the entries are another customer's.

Not in here:
- passwords, two-step sign-in secrets and sessions
- chats, backtests, research, goals and order drafts. They are private to whoever made them, for an
  admin too. Each person downloads their own under Account, Your data
- market prices, which belong to the exchange or the supplier they came from

This is a copy to read or to move elsewhere. It is not a backup: it can't be loaded back.
"""


class DataExport:
    def __init__(self, sessions: Sessions, audit: Audit, runner: ToolRunner) -> None:
        self._sessions = sessions
        self._audit = audit
        self._runner = runner
        self._busy: set[str] = set()  # organisations

    async def own(self, who: Caller) -> StreamingResponse:
        archive = await self._make("account.export", who, self._write_own)
        return archive.response("my-trading-data", datetime.now(UTC))

    async def everything(self, who: Caller) -> StreamingResponse:
        archive = await self._make("data.export", who, self._write_all)
        return archive.response("trading-organisation", datetime.now(UTC))

    async def _make(self, action: str, who: Caller, write: Any) -> Archive:
        organisation = who.organisation_id
        if organisation in self._busy:  # each one reads whole tables
            raise ApiError(
                429,
                "too_many_requests",
                "Another download is being made. Try again in a minute.",
                headers={"Retry-After": "60"},
            )
        self._busy.add(organisation)
        try:
            # First, so that a download is on record even when it breaks off half way.
            async with self._sessions.begin() as session:
                await self._audit.add(session, action, target=who.user or None)
            archive = Archive()
            try:
                await write(archive, who)
            except BaseException:
                archive.close()
                raise
            return archive
        finally:
            self._busy.discard(organisation)

    # --- one person -------------------------------------------------------------------------------

    async def _write_own(self, archive: Archive, who: Caller) -> None:
        await archive.text("README.txt", _OWN_README.format(at=_now(), who=who.user or "the owner"))
        mine = who.user_id  # as layouts, watchlists and sessions name a person
        async with self._sessions() as session:
            user = await session.get(UserRow, mine) if mine else None
            watched = await session.get(WatchlistRow, mine)
            workspace = await session.get(WorkspaceRow, mine)
            assistant = await session.get(AssistantSettingsRow, mine)
        await archive.one("assistant.json", assistant.settings if assistant else {})
        await archive.rows(
            "skills.json",
            self._read(
                select(AssistantSkillRow).where(AssistantSkillRow.owner == mine),
                lambda row: _columns(row, "name", "description", "body", "updated_at"),
            ),
        )
        await archive.rows(
            "memory.json",
            self._read(
                select(AssistantMemoryRow).where(AssistantMemoryRow.owner == mine),
                lambda row: _columns(row, "fact", "created_at"),
            ),
        )
        await archive.one("profile.json", _profile(user) if user else {"login": "owner"})
        await archive.one(
            "watchlist.json",
            {"symbols": watched.symbols, "updated_at": watched.updated_at}
            if watched
            else {"symbols": None},
        )
        await archive.one(
            "workspace.json",
            _columns(workspace, "workspace", "updated_at") if workspace else {"workspace": None},
        )
        of_session = LoginSessionRow.user_id == mine if mine else LoginSessionRow.user_id.is_(None)
        await archive.rows(
            "sessions.json",
            self._read(
                select(LoginSessionRow).where(of_session, LoginSessionRow.expires_at > _utc()),
                lambda row: {
                    "id": public_id(row),
                    **_columns(row, "created_at", "last_seen_at", "expires_at", "client", "agent"),
                },
            ),
        )
        await archive.rows(
            "layouts.json",
            self._read(
                select(LayoutRow).where(LayoutRow.owner == mine),
                lambda row: _columns(row, "layout", "updated_at"),
            ),
        )
        await archive.rows("chats.json", self._chats(who.owner))
        await self._files(archive, who.owner)
        await archive.rows(
            "backtests.json",
            self._read(
                select(BacktestRow).where(BacktestRow.owner_id == who.owner),
                lambda row: _columns(row, "id", "created_at", "strategy", "synthetic", "report"),
            ),
        )
        tested = JobRow.payload["owner"].as_string() == who.owner
        await archive.rows(
            "factor_tests.json",
            self._read(
                select(JobRow).where(JobRow.kind == FACTOR_TEST, tested),
                lambda row: {
                    **_columns(row, "id", "created_at", "status", "error"),
                    "asked": {k: v for k, v in row.payload.items() if k != "owner"},
                    "result": row.progress.get("result"),
                },
            ),
        )
        shown = ("id", "symbol", "question", "status", "report", "error", "created_at")
        await archive.rows(
            "research.json",
            self._maps(
                select(*(research.c[name] for name in shown)).where(
                    research.c.requested_by == who.owner,
                    research.c.organisation_id == current_organisation(),
                )
            ),
        )
        await archive.rows(
            "order_drafts.json",
            self._read(
                select(OrderDraftRow).where(OrderDraftRow.owner_id == who.owner),
                lambda row: _all_columns(row, without=("owner_id",)),
            ),
        )
        await self._own_account(archive, mine)
        await archive.rows("goals.json", self._goals(who.owner))
        await archive.rows(
            "brokers.json",
            self._read(
                select(BrokerConnectionRow).where(BrokerConnectionRow.owner_id == who.owner),
                lambda row: _columns(row, "broker", "account_label", "connected_at", "expires_at"),
            ),
        )
        await archive.rows(
            "assistant_keys.json",
            self._read(
                select(McpKeyRow).where(McpKeyRow.owner_id == who.owner),
                lambda row: _columns(row, "id", "name", "created_at", "expires_at", "last_used_at"),
            ),
        )
        about = select(AuditRow).where(concerns(who.user)).order_by(AuditRow.seq)
        if user is not None:  # someone else may have had the name before
            about = about.where(AuditRow.at >= user.created_at)
        await archive.rows(
            "activity.json",
            self._read(
                about,
                lambda row: {
                    "number": row.seq,
                    "at": row.at,
                    "by": actor_of(row),
                    "action": row.action,
                    "about": user_of(row),
                    "reason": row.reason,
                    "orders": orders_of(row),
                },
            ),
        )

    async def _own_account(self, archive: Archive, user_id: str) -> None:
        """Also while the workspace is back at one account for everyone."""
        row = TraderAccountRow
        async with self._sessions() as session:
            own = await session.scalar(select(row.id).where(row.owner_id == user_id))
        if own is None:
            return
        for name, table, account in _OF_ACCOUNT:
            query = select(table).where(account.startswith(f"org-{current_organisation()}-{own}-"))
            await archive.rows(name, self._read(query, _all_columns))

    async def _chats(self, owner: str) -> AsyncIterator[dict[str, Any]]:
        async with self._sessions() as session:
            query = select(ConversationRow).where(ConversationRow.owner_id == owner)
            for chat in (await session.scalars(query.order_by(ConversationRow.created_at))).all():
                found = await session.scalars(
                    select(MessageRow)
                    .where(MessageRow.conversation_id == chat.id)
                    .order_by(MessageRow.seq)
                )
                yield {
                    **_columns(chat, "id", "title", "created_at", "updated_at"),
                    "messages": [
                        _columns(m, "role", "content", "tool_calls", "created_at") for m in found
                    ],
                }
                session.expunge_all()

    async def _files(self, archive: Archive, owner: str) -> None:
        """The files of the chats, one at a time: together they may be large."""
        row = ChatAttachmentRow
        async with self._sessions() as session:
            ids = (await session.scalars(select(row.id).where(row.owner_id == owner))).all()
            for one in ids:
                found = (
                    await session.execute(select(row.name, row.data).where(row.id == one))
                ).first()
                if found is not None:
                    await archive.file(f"files/{one}-{found.name}", found.data)

    async def _goals(self, owner: str) -> AsyncIterator[dict[str, Any]]:
        async with self._sessions() as session:
            query = select(GoalRow).where(GoalRow.owner_id == owner).order_by(GoalRow.created_at)
            for goal in (await session.scalars(query)).all():
                found = await session.scalars(
                    select(GoalRunRow)
                    .where(GoalRunRow.goal_id == goal.id)
                    .order_by(GoalRunRow.created_at)
                )
                yield {
                    **_all_columns(goal, without=("owner_id", "user_id", "organisation_id")),
                    "runs": [
                        _all_columns(r, without=("goal_id", "organisation_id")) for r in found
                    ],
                }
                session.expunge_all()

    # --- the organisation -------------------------------------------------------------------------

    async def _write_all(self, archive: Archive, who: Caller) -> None:
        await archive.text("README.txt", _ALL_README.format(at=_now(), who=who.user or "the owner"))
        async with self._sessions() as session:
            # The newest of this organisation, not of the chain, which another may have moved on.
            newest = select(AuditRow).order_by(AuditRow.seq.desc()).limit(1)
            head = (await session.scalars(newest)).one()  # at least the entry about this download
        await archive.one("activity_head.json", {"number": head.seq, "hash": head.hash})
        # Only up to that number, so the copy and its newest hash fit while others go on working.
        log = select(AuditRow).where(AuditRow.seq <= head.seq).order_by(AuditRow.seq)
        await archive.rows("activity_log.json", self._read(log, _all_columns))
        await archive.rows(
            "users.json", self._read(select(UserRow).order_by(UserRow.name), _profile)
        )
        for name, table in _SHARED:
            query = select(table).order_by(*table.__table__.primary_key)
            await archive.rows(name, self._read(query, _all_columns))
        await archive.rows("paper/whose.json", self._whose())
        await archive.rows("alerts.json", self._alerts())
        await archive.rows("private.json", self._private())

    async def _whose(self) -> AsyncIterator[dict[str, Any]]:
        row = TraderAccountRow
        query = select(row, UserRow.name).outerjoin(UserRow, UserRow.id == row.owner_id)
        async with self._sessions() as session:
            for account, name in await session.execute(query.order_by(row.created_at, row.id)):
                yield {
                    "account": account.id,
                    "person": name,  # null: they left
                    **_columns(account, "created_at", "closed_at"),
                }

    async def _alerts(self) -> AsyncIterator[dict[str, Any]]:
        """They are kept in a file of their own, behind their tool."""
        try:
            found = await self._runner.run("list_alerts", {"limit": 200})
        except ToolError:
            return
        for alert in found.data.get("alerts", []):
            yield alert

    async def _private(self) -> AsyncIterator[dict[str, Any]]:
        async with self._sessions() as session:
            names = {
                row.id: row.name for row in await session.execute(select(UserRow.id, UserRow.name))
            }
            counts: dict[str, dict[str, int]] = {}
            for what, owner in (
                ("chats", ConversationRow.owner_id),
                ("backtests", BacktestRow.owner_id),
                ("order_drafts", OrderDraftRow.owner_id),
                ("goals", GoalRow.owner_id),
                ("research", research.c.requested_by),
            ):
                counted = select(owner, func.count()).group_by(owner)
                if owner is research.c.requested_by:  # not one of ``Tenant``'s tables
                    counted = counted.where(research.c.organisation_id == current_organisation())
                for who, count in await session.execute(counted):
                    counts.setdefault(who, {})[what] = count
        known = {OWNER: "the owner", "token": "scripts", **names}
        for who, found in counts.items():
            if who in known:  # another one was removed
                yield {"person": known[who], **found}

    # --- reading ----------------------------------------------------------------------------------

    async def _read(self, query: Select[Any], show: Any) -> AsyncIterator[dict[str, Any]]:
        async with self._sessions() as session:
            found = await session.stream_scalars(query.execution_options(yield_per=50))
            async for row in found:
                yield show(row)

    async def _maps(self, query: Select[Any]) -> AsyncIterator[Mapping[str, Any]]:
        async with self._sessions() as session:
            async for row in await session.stream(query.execution_options(yield_per=50)):
                # Column names are not plain text to orjson, which refuses them as keys.
                yield {str(name): value for name, value in row._mapping.items()}


def _columns(row: Base, *names: str) -> dict[str, Any]:
    return {name: getattr(row, name) for name in names}


def _all_columns(row: Base, without: Sequence[str] = ()) -> dict[str, Any]:
    names = (column.key for column in row.__table__.columns if column.key not in without)
    return _columns(row, *names)


def _profile(user: UserRow) -> dict[str, Any]:
    """Named one by one, so that a new column stays out until someone decides about it."""
    return {
        **_columns(user, "name", "role", "email", "created_at", "last_login_at", "password_set_at"),
        "disabled": user.disabled_at is not None,
        "two_step_sign_in": two_step.enabled_now(user),
    }


def _utc() -> datetime:
    return datetime.now(UTC)


def _now() -> str:
    return _utc().astimezone(IST).strftime("%d %B %Y, %H:%M")
