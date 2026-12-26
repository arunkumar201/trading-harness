"""A paper account of an organisation, kept in the database and safe under concurrent use.

Every change runs the same way: load the newest saved state, apply the change, and save it only
if nobody else saved in between. A lock keeps this process in order, and the version number keeps
several processes in order. The account, its orders, its events, their outbox rows and the audit row
are one transaction: if the save fails, the change never happened. ``core.document`` says how the
finished orders are kept out of the saved document. ``trader_accounts`` says whose an account is,
and ``core.company`` what holds for all accounts of an organisation.

After a start nothing may trade until ``recover`` has compared the books. If they differ, the
account is HALTED and says why.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextlib import nullcontext, suppress
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol, cast

import structlog
from harness.abroad import MarketAbroad
from harness.connectors import PaperAccountInput, PaperConnector
from harness.exchange import ExchangeRules
from harness.intraday import OpenSession, Trade
from harness.limit_use import RiskView
from harness.market import MarketDataProvider
from harness.orders import WORKING, Order, OrderState
from harness.paper import (
    AccountSnapshot,
    AccountUse,
    Clock,
    CompanyRules,
    DayResult,
    DomainEvent,
    FinishedOrders,
    OrderChange,
    OrderIdReused,
    OrderTicket,
    OrderView,
    PaperAccount,
    Rates,
    TradingState,
    utc_now,
)
from harness.performance import PaperPerformance, paper_performance
from harness.risk import RiskLimits
from harness.risk.state import freer
from harness.tools import Health, Tool, ToolError, ToolResult
from pydantic import ValidationError
from sqlalchemy import func, insert, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.auth.roles import check_fresh_login, check_role
from harness_api.context import FIRST_ORGANISATION, Caller, Role, acting_as, caller
from harness_api.core import company, document
from harness_api.core.points import reach
from harness_api.core.repository import Repository
from harness_api.db import (
    NEWS,
    DomainEventRow,
    OutboxRow,
    PaperAccountRow,
    PaperOrderRow,
    Sessions,
    is_database_down,
)
from harness_api.drafts import Drafts, DraftTaken
from harness_api.http import DATABASE_DOWN, ApiError
from harness_api.tenancy import current_organisation
from harness_api.trader_accounts import AccountKey, TraderAccounts, account_id_of

log = structlog.get_logger("harness_api.paper")

_ATTEMPTS = 8
_TIMEOUT = 20.0
_UNKNOWN_OUTCOME = (
    "We can't tell whether that was saved. Check the account before you try it again."
)
_LOOKS = frozenset({"account.refresh", "order.fill"})
"""Mostly these change nothing, so they take the lock of the company once they do."""
_FOR_THE_COMPANY = frozenset(
    {"limits.change", "trading.active", "trading.halted", "trading.reducing"}
)
"""What a colleague's change also does to an account that isn't theirs."""
State = dict[str, Any]
Touched = tuple[State | None, State]
"""A saved order before a change and after it. None: it is new."""
Step = Callable[[AsyncSession], Awaitable[None]]
Abroad = Callable[[AsyncSession], Awaitable[Mapping[str, MarketAbroad]]]
"""The markets outside India that the caller's organisation has open now, by code."""

_NO_DOLLARS = (
    "This account can't have dollars, because the US market isn't switched on for it. Nothing was "
    "reset."
)
FIRST_DOLLARS = Decimal("10000.00")
"""What an account gets for practice when the US market opens to it, beside its rupees."""


@dataclass(frozen=True, slots=True)
class Books:
    """What the last comparison of the books said."""

    status: Literal["pending", "ok", "differences", "unreadable"]
    detail: str
    differences: tuple[str, ...] = ()


class Trades(Protocol):
    """The newest trades that may fill orders: ``intraday.SampleTrades`` in the app."""

    def session(self) -> OpenSession | None: ...

    def of(self, symbols: Iterable[str], /) -> dict[str, Trade]: ...


_PENDING = Books("pending", "The account is still being checked after a start.")
_MATCH = Books("ok", "The books agree.")
_UNREADABLE = Books("unreadable", "The saved paper account can't be read, so trading is stopped.")


class _Unreadable(Exception):
    """The saved state is damaged or from a newer version."""


class _Unknown(Exception):
    """The commit started and didn't answer, so it may or may not have happened."""


class PaperService:
    """One account of an organisation. It refuses to work for a caller of another one, and for a
    colleague of the trader whose account it is."""

    def __init__(
        self,
        sessions: Sessions,
        provider: MarketDataProvider,
        audit: Audit,
        *,
        clock: Clock = utc_now,
        draft_minutes: float = 5,
        on_commit: Callable[[], None] = lambda: None,
        rules: ExchangeRules | None = None,
        organisation: str = FIRST_ORGANISATION,
        own: str = "",
        owner: str = "",
        check_on_use: bool = False,
        trades: Trades | None = None,
        gate: asyncio.Lock | None = None,
        rates: Rates | None = None,
        abroad: Abroad | None = None,
    ) -> None:
        """``rules`` is what the exchange has set for each day: ``core.india`` in the app.

        ``own`` and ``owner`` as in ``AccountKey``: whose account it is, if not everyone's.

        ``trades`` fill orders during the day. Without them, orders fill at closes only.

        ``gate`` is one for all accounts of the organisation in this process. They have to change
        one after another, and this keeps those that wait from taking up the database connections.

        ``rates`` lets the account hold another currency than rupees, and ``abroad`` says which
        markets it can trade in with that. An account gets its first dollars when one opens to it.
        Without ``abroad``, as in a replay, ``provider`` stands for every market.

        ``check_on_use``: nobody calls ``recover``, so the first use of the account does.
        """
        self._sessions = sessions
        self.provider = provider
        self.organisation_id = organisation
        self.account_id = account_id_of(organisation, provider.name, own)
        self._own = own
        self._owner = owner
        self._check_on_use = check_on_use
        self._checking = asyncio.Lock()
        self.drafts = Drafts(sessions, audit, self.account_id, draft_minutes)
        self.books = _PENDING
        self._audit = audit
        self._clock = clock
        self.rules = rules
        self._rates = rates
        self._abroad = abroad
        self.trades = trades
        self._on_commit = on_commit
        self._lock = asyncio.Lock()
        self._gate = gate or asyncio.Lock()
        self._saved: tuple[int, State] | None = None
        self._in_rows: dict[str, State] = {}
        """Finished orders that this process has read from their rows, or saved there."""
        self._finished = FinishedOrders()
        """Used under ``_lock`` only."""
        # Set by ``core``: the last step before a commit, which refuses a writer without the lease.
        self.fence: Step | None = None
        # Set by ``core``: the order tables, written in the same transaction as the account.
        self.repository: Repository | None = None
        # Set by ``core`` when an execution adapter fills the orders: gives the account its prices.
        self.prepare: Callable[[PaperAccount], None] | None = None

    @property
    def sessions(self) -> Sessions:
        return self._sessions

    @property
    def saved(self) -> tuple[int, State] | None:
        """Version and state of the account as this process last read or saved it."""
        return self._saved

    # --- starting -------------------------------------------------------------------------------

    async def recover(self) -> Books:
        """Load the account and compare its books. Run once per start, before any trading.

        Loading halts an account whose books differ, and that is saved here.
        """
        async with self._sessions() as session:
            _, state = await self._load(session)
        if state is None:
            self.books = _MATCH  # nothing has been traded yet
            return self.books
        try:
            differences = await self._apply(_differences, "account.recover", None)
        except _Unreadable:
            log.exception("paper_state_unreadable")
            self.books = _UNREADABLE
            return self.books
        except _Unknown as unknown:
            # Checking again is safe, so the start's own retry sees the database error.
            raise unknown.args[0] from None
        if differences:
            self.books = Books(
                "differences", f"The books don't match: {differences[0]}.", differences
            )
            log.error("reconciliation_differences", differences=differences)
        else:
            self.books = _MATCH
        return self.books

    async def _checked(self) -> None:
        """Compare the books before the first use, where no start of the app does it."""
        if not self._check_on_use or self.books.status != "pending":
            return
        self._must_be_ours()
        async with self._checking:
            if self.books.status == "pending":
                with acting_as(Caller(organisation_id=self.organisation_id)):
                    await self.recover()

    def _must_be_ours(self) -> None:
        """The filter on every query already finds nothing for another organisation. But an account
        that isn't found is a new one, so stop before one is made."""
        if current_organisation() != self.organisation_id:
            raise RuntimeError("This paper account belongs to another organisation.")

    async def look(self) -> tuple[TradingState, str | None, Books]:
        """The trading state now, without needing prices."""
        await self._checked()
        if self.books.status in ("pending", "unreadable"):
            return "HALTED", self.books.detail, self.books
        async with self._sessions() as session:
            company_rules = await self._company_rules(session)
            _, state = await self._load(session)
        now, reason = ("ACTIVE", None) if state is None else _trading(state)
        if company_rules is not None and freer(now, company_rules.on_entry[0]):
            # It is saved with the next change of this account.
            now, reason = company_rules.on_entry
        return now, reason, self.books

    # --- using the account ----------------------------------------------------------------------

    async def snapshot(self) -> AccountSnapshot:
        return await self.apply(lambda account: account.snapshot(), "account.refresh")

    async def day_result(self) -> DayResult:
        return await self.apply(lambda account: account.day_result(), "account.refresh")

    async def risk(self) -> RiskView:
        return await self.apply(lambda account: account.risk(), "account.refresh")

    async def performance(self) -> PaperPerformance:
        """The equity curve and what follows from it, from the sessions that were saved since the
        last reset."""

        def look(account: PaperAccount) -> tuple[date, Decimal, list[tuple[str, State]]]:
            equity = account.equity()
            events: list[tuple[str, State]] = [(e.type, e.payload) for e in account.pending_events]
            return account.snapshot().as_of, equity, events

        as_of, equity, new = await self.apply(look, "account.refresh")
        row = DomainEventRow
        async with self._sessions() as session:
            reset = await session.scalar(
                select(func.max(row.seq)).where(
                    row.account_id == self.account_id, row.type == "AccountReset"
                )
            )
            saved = await session.execute(
                select(row.type, row.payload)
                .where(
                    row.account_id == self.account_id,
                    row.type.in_(("SessionStarted", "LedgerCorrected")),
                    row.seq > (reset or 0),
                )
                .order_by(row.seq)
            )
            # When ``core`` writes, sessions it hasn't saved yet are only in ``new``.
            started = _curve([*((kind, payload) for kind, payload in saved), *new])
        return await asyncio.to_thread(
            paper_performance,
            self.provider,
            started,
            as_of=as_of,
            equity=equity,
        )

    async def place(self, ticket: OrderTicket) -> OrderView:
        try:
            return await self.apply(lambda account: account.place_order(ticket), "order.place")
        except OrderIdReused as error:
            raise ApiError(409, "conflict", str(error)) from error

    async def match(self) -> None:
        """Let the newest trades fill waiting orders. Only the process that writes the account may
        call this. It costs nothing while no order waits or no trades come in."""
        if self.trades is None or self.books.status in ("pending", "unreadable"):
            return
        if self.trades.session() is None:
            return
        saved = self._saved
        if saved is None:
            async with self._sessions() as session:
                _, state = await self._load(session)
        else:
            state = saved[1]
        waiting = {
            o["symbol"]
            for o in (state or {}).get("orders", ())
            if OrderState(o["state"]) in WORKING
        }
        if state is None or not waiting:
            return
        # Read before the account is: an order placed from here on is newer than all of them.
        found = self.trades.of(waiting | state["positions"].keys())
        if waiting & found.keys():
            await self.apply(lambda account: account.match(found), "order.fill")

    async def orders(
        self, limit: int, before: str | None = None
    ) -> tuple[list[OrderView], str | None]:
        """Newest first, and the cursor for the page after it. ``before`` is such a cursor."""
        with suppress(ToolError):  # no prices: the saved orders can still be shown
            await self.snapshot()
        return await self._saved_orders(limit, before)

    async def _saved_orders(
        self, limit: int, before: str | None
    ) -> tuple[list[OrderView], str | None]:
        row = PaperOrderRow
        query = select(row).where(row.account_id == self.account_id)
        async with self._sessions() as session:
            if before is not None:
                last = await session.get(row, (self.account_id, before))
                if last is None:
                    raise ApiError(422, "invalid_request", "There is no such cursor.")
                query = query.where(tuple_(row.placed_at, row.id) < tuple_(last.placed_at, last.id))
            query = query.order_by(row.placed_at.desc(), row.id.desc()).limit(limit + 1)
            synthetic = self.provider.synthetic  # the account is per price source
            found = [
                Order.from_state(r.detail).view(synthetic=synthetic)
                for r in await session.scalars(query)
            ]
        page = found[:limit]
        return page, page[-1].id if len(found) > limit else None

    async def placed(self, ticket: OrderTicket) -> OrderView | None:
        """The order that this idempotency key placed, also one the account has forgotten."""
        key = ticket.client_order_id
        if self.repository is None or key is None:
            return None
        async with self._sessions() as session:
            order = await self.repository.placed(session, key)
        if order is None:
            return None
        if not order.is_for(ticket):
            raise ApiError(409, "conflict", str(OrderIdReused()))
        return order.view(synthetic=self.provider.synthetic)

    async def has_order(self, order_id: str) -> bool:
        async with self._sessions() as session:
            return await session.get(PaperOrderRow, (self.account_id, order_id)) is not None

    async def cancel(self, order_id: str) -> OrderView:
        return await self.apply(lambda account: account.cancel_order(order_id), "order.cancel")

    async def modify(
        self,
        order_id: str,
        *,
        quantity: int | None = None,
        price: Decimal | None = None,
        trigger_price: Decimal | None = None,
    ) -> OrderView:
        """Change a waiting order in one step, after every check that a new order passes."""

        def change(account: PaperAccount) -> OrderChange:
            return account.modify_order(
                order_id, quantity=quantity, price=price, trigger_price=trigger_price
            )

        try:
            done = await self.apply(change, "order.modify")
        except ValidationError as error:
            why = error.errors()[0]["msg"].removeprefix("Value error, ")
            raise ApiError(422, "invalid_request", f"The order can't be changed: {why}.") from error
        if done.refused is None:
            return done.order
        # Raised here and not in ``change``, because a refusal for a loss also stops trading.
        waits = done.order.status in ("OPEN", "PARTIAL")
        rest = "The order waits as it was." if waits else "The order was cancelled."
        raise ApiError(409, "conflict", f"{done.refused.reason} {rest}")

    async def reset(
        self, starting_cash: Decimal, reason: str, starting_dollars: Decimal | None = None
    ) -> AccountSnapshot:
        """Start again with this much cash. Only an admin who just logged in, never a script.

        Where the US market is open, the account starts with dollars too: ``FIRST_DOLLARS`` unless
        ``starting_dollars`` says how many.
        """
        who = caller()
        check_role(who, Role.ADMIN)
        check_fresh_login(who)
        dollars = FIRST_DOLLARS if starting_dollars is None else starting_dollars

        def start_again(account: PaperAccount) -> AccountSnapshot:
            other_cash = dict.fromkeys(account.currencies_abroad, dollars)
            if starting_dollars is not None and not other_cash:
                raise ToolError(_NO_DOLLARS)
            return account.reset(
                starting_cash, operator=who.actor, reason=reason, other_cash=other_cash
            )

        return await self.apply(start_again, "trading.reset", reason)

    async def set_trading_state(self, state: TradingState, reason: str) -> AccountSnapshot:
        """Of this account. ``core.company.check_may_set`` says who may."""
        who = caller()
        company.check_may_set(who, state)
        return await self.apply(
            lambda account: account.set_trading_state(state, actor=who.as_actor, reason=reason),
            f"trading.{state.lower()}",
            reason,
        )

    async def set_limits(self, limits: RiskLimits, reason: str) -> AccountSnapshot:
        """Only an admin who just logged in. ``limits.version`` is the version that was edited."""
        who = caller()
        check_role(who, Role.ADMIN)
        check_fresh_login(who)

        def change(account: PaperAccount) -> AccountSnapshot:
            now = account.limits.version
            if limits.model_copy(update={"version": now}) == account.limits:
                return account.snapshot()  # a repeat changes nothing
            company.check_newest(limits, account.limits)
            account.set_limits(limits, operator=who.actor, reason=reason)
            return account.snapshot()

        return await self.apply(change, "limits.change", reason)

    async def close(self) -> None:
        """Nothing to close here. The one that writes through ``core`` has a connection."""

    async def confirm(self, draft_id: str, seen_hash: str) -> OrderView:
        """Place the order the person saw, exactly once. A second confirm returns that order."""
        if not caller().is_person:
            raise ApiError(403, "forbidden", "Only a person can confirm a draft.")
        ticket, placed = await self.drafts.look(draft_id, seen_hash)
        if placed is not None:
            return await self._newest(placed)

        async def claim(session: AsyncSession) -> None:
            await self.drafts.claim(session, draft_id, seen_hash)

        async def record(session: AsyncSession, order: OrderView) -> None:
            await self.drafts.record_order(session, draft_id, order)

        try:
            return await self.apply(
                lambda account: account.place_order(ticket),
                "draft.confirm",
                first=claim,
                last=record,
            )
        except DraftTaken:
            # This raises if it was dismissed, expired or changed.
            _, placed = await self.drafts.look(draft_id, seen_hash)
            if placed is None:
                raise ApiError(409, "conflict", "This draft is being confirmed.") from None
            return placed

    async def _newest(self, order: OrderView) -> OrderView:
        shown = (await self.snapshot()).orders
        return next((o for o in shown if o.id == order.id), order)

    async def apply[R](
        self,
        change: Callable[[PaperAccount], R],
        action: str,
        reason: str | None = None,
        *,
        first: Step | None = None,
        last: Callable[[AsyncSession, R], Awaitable[None]] | None = None,
    ) -> R:
        """Run ``change`` on the account and save the outcome.

        ``change`` may run more than once if another process saves first, always on a fresh
        account, so it must not have effects outside the account. ``first`` and ``last`` run in
        the same transaction, before and after it.
        """
        who = caller().user_id
        if self._owner and who not in ("", self._owner) and action not in _FOR_THE_COMPANY:
            raise RuntimeError("This paper account belongs to another trader.")
        await self._checked()
        if self.books.status in ("pending", "unreadable"):
            raise ApiError(503, "unavailable", self.books.detail)
        try:
            # Shielded, so a client that disconnects can't stop a save half way.
            return await asyncio.shield(
                asyncio.ensure_future(self._apply(change, action, reason, first, last))
            )
        except _Unreadable as error:
            log.exception("paper_state_unreadable")
            raise ApiError(503, "unavailable", _UNREADABLE.detail) from error
        except _Unknown as error:
            log.error("paper_outcome_unknown", action=action)
            raise ApiError(503, "outcome_unknown", _UNKNOWN_OUTCOME) from error

    async def _apply[R](
        self,
        change: Callable[[PaperAccount], R],
        action: str,
        reason: str | None,
        first: Step | None = None,
        last: Callable[[AsyncSession, R], Awaitable[None]] | None = None,
    ) -> R:
        committing = False  # from here on, a failure no longer means nothing was saved
        held = action not in _LOOKS
        try:
            async with asyncio.timeout(_TIMEOUT), self._lock:
                for attempt in range(_ATTEMPTS):
                    async with self._gate if held else nullcontext(), self._sessions() as session:
                        if held:
                            await company.hold(session)
                        if first is not None:
                            await first(session)
                        company_rules = await self._company_rules(session)
                        if not self._own and action not in _LOOKS | _FOR_THE_COMPANY:
                            await company.may_use_shared(session, company_rules)
                        abroad = await self._open_abroad(session)
                        version, before = await self._load(session)
                        outcome, after, events, use = await asyncio.to_thread(
                            self._work, before, change, company_rules, abroad
                        )
                        changed = after != before
                        if not changed and first is None:
                            return outcome
                        if not held:
                            held = True  # and do it again, on what is there now
                            continue
                        if not changed or await self._save(session, version, before, after, use):
                            if changed:
                                _only_a_person_loosens(before, after)
                                _no_freer_than_its_company(after, company_rules)
                                _only_an_admin_changes_limits(before, after, company_rules)
                                _only_an_admin_resets(before, after)
                                if company_rules is not None and action == "trading.halted":
                                    await company.stop_too(
                                        session, self.account_id, company_rules, reason
                                    )
                                touched = _touched(before, after, events)
                                ended = document.finished_in(after)
                                await self._copy_orders(session, touched, ended)
                                await self._record(session, version + 1, before, after, events)
                                await self._write_audit(
                                    session, action, reason, before, after, touched
                                )
                            if last is not None:
                                await last(session, outcome)
                            if self.fence is not None:
                                await self.fence(session)
                            reach("before_commit")
                            committing = True
                            await session.commit()
                            reach("after_commit")
                            if changed:
                                self._saved = (version + 1, after)
                                self._in_rows = ended
                                self._on_commit()
                            return outcome
                        await session.rollback()
                    log.info("paper_conflict", attempt=attempt)
                    self._saved = None
                    await asyncio.sleep(0.005 * 2**attempt)
        except Exception as error:
            if committing and (isinstance(error, TimeoutError) or is_database_down(error)):
                raise _Unknown(error) from error
            if isinstance(error, TimeoutError):
                raise ApiError(
                    503, "unavailable", "Saving took too long. Nothing was changed."
                ) from None
            raise
        raise ApiError(503, "unavailable", "The paper account is busy. Try again in a moment.")

    def _work[R](
        self,
        before: State | None,
        change: Callable[[PaperAccount], R],
        company_rules: CompanyRules | None = None,
        abroad: Mapping[str, MarketAbroad] | None = None,
    ) -> tuple[R, State, list[DomainEvent], AccountUse]:
        if before is None:
            account = PaperAccount(
                self.provider,
                limits=None if company_rules is None else company_rules.limits,
                account_id=self.account_id,
                clock=self._clock,
                rules=self.rules,
                finished=self._finished,
                rates=self._rates,
                abroad=abroad,
            )
        else:
            try:
                account = PaperAccount.from_state(
                    before,
                    self.provider,
                    account_id=self.account_id,
                    clock=self._clock,
                    rules=self.rules,
                    finished=self._finished,
                    rates=self._rates,
                    abroad=abroad,
                )
            except (ValueError, KeyError, TypeError, ArithmeticError) as error:
                raise _Unreadable(str(error)) from error
        if self.prepare is not None:
            self.prepare(account)
        if self.trades is not None:
            account.offer(self.trades.session())
        if company_rules is not None:
            account.follow(company_rules)
        for currency in account.currencies_abroad:
            account.open_purse(currency, FIRST_DOLLARS, reason="The US market was opened.")
        outcome = change(account)
        return outcome, account.to_state(), account.drain_events(), account.use()

    # --- storage --------------------------------------------------------------------------------

    async def _company_rules(self, session: AsyncSession) -> CompanyRules | None:
        return await company.rules(session, self.account_id, self._own, self.provider.name)

    async def _open_abroad(self, session: AsyncSession) -> Mapping[str, MarketAbroad] | None:
        return None if self._abroad is None else await self._abroad(session)

    async def standing(self, session: AsyncSession) -> company.Standing:
        """What a company takes over from its shared account. It also puts right what this account
        adds to the total, for one that was last saved before there was a total."""
        abroad = await self._open_abroad(session)
        _, state = await self._load(session)
        try:
            limits, _, _, use = await asyncio.to_thread(
                self._work, state, lambda account: account.limits, None, abroad
            )
        except _Unreadable as error:
            raise ApiError(503, "unavailable", _UNREADABLE.detail) from error
        await session.execute(
            update(PaperAccountRow)
            .where(PaperAccountRow.id == self.account_id)
            .values(**company.figures(use))
        )
        now, reason = ("ACTIVE", None) if state is None else _trading(state)
        return company.Standing(limits, now, reason or "")

    async def _load(self, session: AsyncSession) -> tuple[int, State | None]:
        self._must_be_ours()
        held = self._saved
        version = await session.scalar(
            select(PaperAccountRow.version).where(PaperAccountRow.id == self.account_id)
        )
        if version is None:
            return 0, None
        # The state is only read again when another process has changed it.
        if self._saved is not None and self._saved[0] == version:
            return self._saved
        row = (
            await session.execute(
                select(PaperAccountRow.version, PaperAccountRow.state).where(
                    PaperAccountRow.id == self.account_id
                )
            )
        ).one()
        try:
            state = await document.whole(session, self.account_id, row.state, self._in_rows)
        except document.LostOrders:
            # ``PaperAccount`` refuses the split document, so nothing trades on what is left.
            log.exception("paper_orders_lost", account=self.account_id)
            return row.version, row.state
        # Another task may have saved while the rows were read. ``saved`` must not go back then.
        if self._saved is held:
            self._in_rows = {} if state is row.state else document.finished_in(state)
            self._saved = (row.version, state)
        return row.version, state

    async def _save(
        self,
        session: AsyncSession,
        version: int,
        before: State | None,
        after: State,
        use: AccountUse,
    ) -> bool:
        """Save on top of ``version``. False when another process was first."""
        now, saved, counts = datetime.now(UTC), document.split(after), company.figures(use)
        counts["missed_stop"] = False  # ``follow`` came before any change
        if before is None:
            try:
                await session.execute(
                    insert(PaperAccountRow).values(
                        id=self.account_id, version=1, state=saved, updated_at=now, **counts
                    )
                )
            except IntegrityError:
                return False
            return True
        changed = await session.execute(
            update(PaperAccountRow)
            .where(PaperAccountRow.id == self.account_id, PaperAccountRow.version == version)
            .values(version=version + 1, state=saved, updated_at=now, **counts)
            .returning(PaperAccountRow.version)
        )
        return changed.first() is not None

    async def _record(
        self,
        session: AsyncSession,
        version: int,
        before: State | None,
        after: State,
        events: list[DomainEvent],
    ) -> None:
        trace_id = caller().trace_id or None
        if self.repository is not None:
            await self.repository.save(session, version, before, after, events, trace_id)
        if not events:
            return
        now = datetime.now(UTC)
        await session.execute(
            insert(DomainEventRow),
            [
                {
                    "id": event.id,
                    "account_id": self.account_id,
                    "account_version": version,
                    "type": event.type,
                    "payload": event.payload,
                    "trace_id": trace_id,
                    "at": event.at,
                }
                for event in events
            ],
        )
        await session.execute(
            insert(OutboxRow),
            [
                {
                    "event_id": event.id,
                    "type": event.type,
                    "payload": {**event.model_dump(mode="json"), "trace_id": trace_id},
                    "created_at": now,
                }
                for event in events
            ],
        )
        if session.get_bind().dialect.name == "postgresql":  # wakes the relay after the commit
            await session.execute(select(func.pg_notify(NEWS, "")))

    async def _write_audit(
        self,
        session: AsyncSession,
        action: str,
        reason: str | None,
        before: State | None,
        after: State,
        touched: list[Touched],
    ) -> None:
        with_limits = _limits_changed(before, after)
        if reason is None:
            reason = next((r for _, order in touched if (r := order.get("reason"))), None)
        await self._audit.add(
            session,
            action,
            target=self.account_id,
            before=None
            if before is None
            else _summary(before, [old for old, _ in touched if old is not None], with_limits),
            after=_summary(after, [new for _, new in touched], with_limits),
            reason=reason,
            limits_version=after["limits"]["version"],
        )

    async def _copy_orders(
        self, session: AsyncSession, touched: list[Touched], ended: dict[str, State]
    ) -> None:
        """Write each order that changed. The ``ended`` ones are only here from now on."""
        added = [new for old, new in touched if old is None]
        changed = [new for old, new in touched if old is not None]
        written = {new["id"] for _, new in touched}
        unsure = [
            order
            for order_id, order in ended.items()
            if order_id not in self._in_rows and order_id not in written
        ]
        if unsure:  # they are still in the document, and leave it with this save
            rows = await document.copies(session, self.account_id, [o["id"] for o in unsure])
            changed += [order for order in unsure if rows.get(order["id"]) != order]
        for order in changed:
            found = await session.execute(
                update(PaperOrderRow)
                .where(
                    PaperOrderRow.account_id == self.account_id,
                    PaperOrderRow.id == order["id"],
                )
                .values(quantity=order["quantity"], status=order["status"], detail=order)
                .returning(PaperOrderRow.id)
            )
            if found.first() is None:
                added.append(order)
        if added:
            await session.execute(
                insert(PaperOrderRow),
                [
                    {
                        "account_id": self.account_id,
                        "id": order["id"],
                        "symbol": order["symbol"],
                        "side": order["side"],
                        "quantity": order["quantity"],
                        "status": order["status"],
                        "placed_at": order["placed_at"],
                        "detail": order,
                    }
                    for order in added
                ],
            )


def _differences(account: PaperAccount) -> tuple[str, ...]:
    return tuple(str(d) for d in account.reconcile())


def _curve(events: Iterable[tuple[str, State]]) -> list[State]:
    """What each session started with, by session. Of an event that is there twice the first counts.

    The first dollars of an account count from its first day, or they would look like a profit.
    """
    started: dict[str, State] = {}
    given = set()
    for kind, payload in events:
        if kind == "SessionStarted":
            started.setdefault(payload["session"], dict(payload))
        elif "added" in payload and (currency := payload["entry"]["currency"]) not in given:
            given.add(currency)
            for each in started.values():
                worth = Decimal(each["day_start_equity"]) + Decimal(payload["added"])
                each["day_start_equity"] = str(worth)
    return [started[day] for day in sorted(started)]


def _touched(before: State | None, after: State, events: Iterable[DomainEvent]) -> list[Touched]:
    """Each order that is new or changed, with what it was before.

    A full account may forget an order in the very change that ended it. Only the events have it.
    """
    old = {order["id"]: order for order in (before or {}).get("orders", [])}
    newest = {o["id"]: o for event in events if (o := event.payload.get("order")) is not None}
    kept = {order["id"] for order in after["orders"]} if newest else set()
    return [
        (old.get(order_id), order) for order_id, order in newest.items() if order_id not in kept
    ] + [
        (previous, order)
        for order in after["orders"]
        # Most are finished and the very same dict, which needs no comparing.
        if (previous := old.get(order["id"])) is not order and previous != order
    ]


def _trading(state: State) -> tuple[TradingState, str | None]:
    if "trading_state" in state:
        return state["trading_state"]["state"], state["trading_state"]["reason"]
    stop = state["kill_switch"]  # saved before trading states existed
    return ("HALTED", stop["reason"]) if stop["engaged"] else ("ACTIVE", None)


def _limits_changed(before: State | None, after: State) -> bool:
    if before is None:
        return False
    # Saved before limits had a version: the first one.
    return bool(before["limits"].get("version", 1) != after["limits"]["version"])


def _summary(
    state: State, orders: list[dict[str, Any]], with_limits: bool = False
) -> dict[str, Any]:
    trading, reason = _trading(state)
    others = state.get("purses", {})
    return {
        "trading_state": trading,
        "trading_state_reason": reason,
        "cash": state["cash"],
        **({"other_cash": {c: p["cash"] for c, p in others.items()}} if others else {}),
        "positions": {symbol: p["quantity"] for symbol, p in state["positions"].items()},
        "orders": orders,
        **({"limits": state["limits"]} if with_limits else {}),
    }


def _only_a_person_loosens(before: State | None, after: State) -> None:
    """The last line of defence: whatever code ran, only a person can allow more trading."""
    if before is None or caller().is_person:
        return
    if freer(_trading(after)[0], _trading(before)[0]):
        raise ApiError(403, "forbidden", "Only a person who is logged in can start trading again.")


def _no_freer_than_its_company(after: State, company_rules: CompanyRules | None) -> None:
    """The company starts first and then each account. Someone may have stopped it in between."""
    if company_rules is not None and freer(_trading(after)[0], company_rules.state):
        why = company_rules.state_reason
        raise ApiError(409, "conflict", f"Trading was stopped again just now: {why}")


def _only_an_admin_changes_limits(
    before: State | None, after: State, company_rules: CompanyRules | None
) -> None:
    """The same for the limits, whatever code ran. Those of a company are set in its row."""
    if company_rules is not None:
        if after["limits"] != company_rules.limits.to_state():
            raise ApiError(409, "conflict", "The limits changed just now. Load them again.")
        return
    if _limits_changed(before, after):
        check_role(caller(), Role.ADMIN)
        check_fresh_login(caller())


def _only_an_admin_resets(before: State | None, after: State) -> None:
    if after.get("reset_at") != (before or {}).get("reset_at"):
        check_role(caller(), Role.ADMIN)
        check_fresh_login(caller())


class PaperAccounts:
    """The accounts that this process has used, each opened when it is first needed."""

    def __init__(
        self,
        first: PaperService,
        make: Callable[[AccountKey], PaperService],
        sessions: Sessions,
        audit: Audit,
        *,
        writes: bool,
    ) -> None:
        """``writes``: this process changes the accounts itself, and no ``core`` does."""
        self._accounts = {AccountKey(first.organisation_id): first}
        self._make = make
        self._writes = writes
        self.company = company.Company(sessions, audit)
        self.known = TraderAccounts(sessions)

    def open(self, key: AccountKey) -> PaperService:
        if key not in self._accounts:
            self._accounts[key] = self._make(key)
        return self._accounts[key]

    async def mine(self) -> PaperService:
        """The account that the caller trades in, and never a colleague's."""
        return self.open(await self.known.mine())

    def ours(self) -> PaperService:
        """The account that the caller's organisation shares, and never another one."""
        return self.open(AccountKey(current_organisation()))

    async def trading(self) -> list[PaperService]:
        """Every account in which an order may fill now."""
        return [self.open(key) for key in await self.known.running()]

    async def set_trading_state(self, state: TradingState, reason: str) -> AccountSnapshot:
        """For the whole company. ``core.fleet`` does the same where ``core`` has the accounts."""
        mine = await self.mine()
        if self._writes and await self.company.set_state(state, reason):
            others = [a.set_trading_state(state, reason) for a in await self._others(mine)]
            return await company.everywhere(mine.set_trading_state(state, reason), others)
        return await mine.set_trading_state(state, reason)

    async def set_limits(self, limits: RiskLimits, reason: str) -> AccountSnapshot:
        mine = await self.mine()
        if self._writes and await self.company.set_limits(limits, reason):
            others = [a.set_limits(limits, reason) for a in await self._others(mine)]
            return await company.everywhere(mine.set_limits(limits, reason), others)
        return await mine.set_limits(limits, reason)

    async def choose(self, wanted: company.PaperSettings) -> None:
        """One shared account for the caller's company, or one for each trader."""
        await self.company.choose(wanted, self.ours().standing)

    async def _others(self, mine: PaperService) -> list[PaperService]:
        ours = [self.open(key) for key in await self.known.ours()]
        return [account for account in ours if account is not mine]

    async def close(self) -> None:
        for account in self._accounts.values():
            await account.close()


@dataclass(frozen=True, slots=True)
class _Prices:
    provider: MarketDataProvider


class StoredPaperConnector(PaperConnector):
    """The harness's paper tools, with every read and change going through the database.

    The base class reaches the account only through ``read`` and ``change``, and otherwise asks it
    just for its price provider. So no account is held here, and none can go out of date.
    """

    def __init__(
        self, mine: Callable[[], Awaitable[PaperService]], provider: MarketDataProvider
    ) -> None:
        """``mine`` gives the account of whoever calls the tool."""
        super().__init__(cast("PaperAccount", _Prices(provider)))
        self._mine = mine

    def tools(self) -> Iterable[Tool]:
        for tool in super().tools():
            if tool.name == "draft_paper_order":
                yield replace(tool, handler=self._saving_draft(tool.handler))
            else:
                yield tool
        yield Tool(
            name="get_paper_performance",
            description="How the paper account did since it started: daily equity, return after "
            "charges, worst fall, volatility and Sharpe, against holding every stock equally. "
            "Fractions: 0.05 is 5%. A figure without a value says why; never estimate it.",
            input_model=PaperAccountInput,
            handler=self._performance,
        )

    async def _performance(self, args: PaperAccountInput) -> ToolResult:
        found = await (await self._mine()).performance()
        parts = [
            f"{name}: {metric.reason if metric.value is None else f'{metric.value:.2%}.'}"
            for name, metric in (
                ("Return after charges", found.total_return),
                ("Benchmark", found.benchmark.total_return),
                ("Worst fall", found.max_drawdown),
            )
        ]
        return ToolResult(
            summary=f"The paper account from {found.since} to {found.as_of}. {' '.join(parts)}",
            data=found.model_dump(mode="json"),
            source=f"Paper account on {found.source}",
            as_of=found.as_of.isoformat(),
            synthetic=found.synthetic,
        )

    def _saving_draft(
        self, check: Callable[[Any], Awaitable[ToolResult]]
    ) -> Callable[[Any], Awaitable[ToolResult]]:
        async def handle(ticket: OrderTicket) -> ToolResult:
            result = await check(ticket)
            draft = await (await self._mine()).drafts.create(result.data["draft"])
            result.data = {**result.data, "draft": draft}
            return result

        return handle

    async def status(self) -> tuple[Health, str]:
        try:
            books = (await self._mine()).books
            if books.status != "ok":
                return Health.DEGRADED, books.detail
            return await super().status()
        except Exception as error:
            if is_database_down(error):
                return Health.DOWN, DATABASE_DOWN
            raise

    async def cancel(self, order_id: str) -> OrderView:
        return await (await self._mine()).cancel(order_id)

    async def read[T](self, action: Callable[[PaperAccount], T]) -> T:
        return await (await self._mine()).apply(action, "account.refresh")

    async def change[T](self, action: Callable[[PaperAccount], T]) -> T:
        raise RuntimeError("the paper service makes every change")
