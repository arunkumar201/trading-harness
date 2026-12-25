"""Orders at a person's own broker, each confirmed by hand.

This is the only place that is given a :class:`~harness.brokers.trading.Trader`. No tool, chat, goal
or assistant reaches it, and every method refuses a caller who isn't a person at the screen.

An order is first a draft, after every check. Confirming runs the checks again on what the broker
says then, takes the draft in one transaction, and sends it once. When no clear answer comes back it
is ``unknown``: it is looked up at the broker and never sent again. So is one that was still
``sending`` when the app stopped.
"""

from __future__ import annotations

import asyncio
import secrets
import uuid
from collections.abc import Callable, Iterable, Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from harness.brokers import Broker
from harness.brokers.errors import BrokerError, LoginEnded, OutcomeUnknown, Rejected
from harness.brokers.trading import BrokerOrder, LiveOrder, Trader
from sqlalchemy import func, insert, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.auth.roles import check_fresh_login
from harness_api.broker_checks import (
    CURRENCY,
    Account,
    Refused,
    by_ids,
    check_cash,
    check_holdings,
    check_size,
    check_state,
)
from harness_api.broker_connections import BrokerConnections, only_a_person
from harness_api.context import caller
from harness_api.db import BrokerOrderRow, Sessions
from harness_api.http import ApiError
from harness_api.paper import PaperService
from harness_api.schemas import BrokerOrderRequest
from harness_api.settings import Settings

log = structlog.get_logger("harness_api.broker_orders")

_DRAFT_LIVES = timedelta(minutes=5)
_SEND_SECONDS = 30.0
# After this a row that is still "sending" was left behind: longer than sending may take.
_LEFT_BEHIND = timedelta(seconds=60)
_ORDER_LIVES = timedelta(days=1)  # an order is good for the day only
_LOOK_FOR = timedelta(days=3)  # how long an unknown one is looked up
_MOST_LOOKUPS = 10
_SHOWN = 100
# Servers' clocks differ a little.
_CLOCKS = timedelta(seconds=10)
_LIVE = ("sending", "open", "unknown")
_UNKNOWN = "It isn't known whether the broker has this order. Look there before you order again."


class _Taken(Exception):
    """Another request confirmed the draft first, or its time ran out."""


class BrokerOrders:
    """All of it is about the caller's own orders."""

    def __init__(
        self,
        sessions: Sessions,
        audit: Audit,
        connections: BrokerConnections,
        traders: Iterable[Trader],
        paper: Callable[[], PaperService],
        settings: Settings,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._connections = connections
        self._traders = {trader.id: trader for trader in traders}
        self._paper = paper
        self._mode = settings.broker_orders
        self._max_usd = settings.broker_max_order_usd
        self._clock = clock
        self._sending: set[asyncio.Task[Any]] = set()

    async def close(self) -> None:
        """Let what is on its way get its answer. Each has a time limit."""
        await asyncio.gather(*self._sending, return_exceptions=True)

    # --- making an order ------------------------------------------------------------------------

    async def preview(self, broker_id: str, wish: BrokerOrderRequest) -> dict[str, Any]:
        only_a_person()
        # Digits and letters only, and short enough for every broker.
        order = LiveOrder(**wish.model_dump(), client_order_id=secrets.token_hex(10))
        now = self._clock()
        values = {
            "id": uuid.uuid4().hex,
            "owner_id": caller().owner,
            "broker": broker_id,
            **order.model_dump(),
            "currency": CURRENCY[order.exchange],
            "status": "draft",
            "filled_quantity": 0,
            "created_at": now,
            "expires_at": now + _DRAFT_LIVES,
        }
        try:
            trader, account = await self._ask(broker_id, order)
            values["demo"] = trader.demo
            async with self._sessions.begin() as session:
                await self._note(session, "order.broker_preview", values)
                await self._check(session, broker_id, order, account)
                await session.execute(insert(BrokerOrderRow).values(**values))
        except Refused as no:
            await self._note_refusal(values, no)
            raise
        return await self._now(broker_id, values["id"])

    async def confirm(self, broker_id: str, order_id: str) -> dict[str, Any]:
        """Send the draft, once. A second confirm returns the same order."""
        only_a_person()
        check_fresh_login(caller())
        row = await self._get(broker_id, order_id)
        if row.status != "draft":
            return self._shown(row)
        order = LiveOrder.model_validate(
            {name: getattr(row, name) for name in LiveOrder.model_fields}
        )
        try:
            trader, account = await self._ask(broker_id, order)
            await self._claim(row, order, account)
        except Refused as no:
            await self._note_refusal(_values(row), no)
            raise
        except _Taken:
            row = await self._get(broker_id, order_id)
            if row.status == "draft":
                raise ApiError(
                    410, "draft_expired", "This order waited too long. Nothing was sent."
                ) from None
            return self._shown(row)
        # Shielded, so a browser that goes away can't leave it half sent.
        task = asyncio.create_task(self._send(trader, account.token, row, order))
        self._sending.add(task)
        task.add_done_callback(self._sending.discard)
        try:
            await asyncio.shield(task)
            return await self._now(broker_id, order_id)
        except (SQLAlchemyError, OSError) as error:
            log.error("broker_order_not_saved", order=order_id, error=type(error).__name__)
            raise ApiError(503, "outcome_unknown", _UNKNOWN) from error

    async def _claim(self, row: BrokerOrderRow, order: LiveOrder, account: Account) -> None:
        async with self._sessions.begin() as session:
            # First, because its lock puts all confirms in line: the next one sees this one's row.
            await self._note(session, "order.broker_confirm", _values(row))
            await self._check(session, row.broker, order, account, sending=True)
            now = self._clock()
            taken = await session.scalar(
                update(BrokerOrderRow)
                .where(
                    BrokerOrderRow.id == row.id,
                    BrokerOrderRow.owner_id == caller().owner,
                    BrokerOrderRow.status == "draft",
                    BrokerOrderRow.expires_at > now,
                )
                .values(status="sending", sent_at=now)
                .returning(BrokerOrderRow.id)
            )
            if taken is None:
                raise _Taken

    async def _send(
        self, trader: Trader, token: str, row: BrokerOrderRow, order: LiveOrder
    ) -> None:
        found: dict[str, Any]
        try:
            async with asyncio.timeout(_SEND_SECONDS):
                sent_as = await trader.place(token, order)
            if not sent_as:
                raise OutcomeUnknown("The broker gave no order id.")
            found = {"status": "open", "broker_order_id": sent_as}
        except (Rejected, LoginEnded) as error:
            found = {"status": "rejected", "message": str(error)}
        except Exception as error:
            log.warning("broker_order_unknown", order=row.id, error=type(error).__name__)
            said = f"{error} " if isinstance(error, BrokerError) else ""
            found = {"status": "unknown", "message": said + _UNKNOWN}
        await self._settle(row, ("sending",), found)

    # --- the checks -----------------------------------------------------------------------------

    def _may_send(self, broker: Broker) -> Trader:
        """The switch was asked by ``BrokerConnections``. This is about the server's settings."""
        trader = self._traders.get(broker.id)
        if trader is None:
            raise Refused("no_orders_there", f"{broker.title} takes no orders from this app.")
        if self._mode == "off":
            raise Refused("orders_off", "Orders to brokers are turned off on this server.")
        if self._mode != "live" and not (trader.demo and broker.demo):
            raise Refused("demo_only", "This server sends orders to demo accounts only.")
        return trader

    async def _ask(self, broker_id: str, order: LiveOrder) -> tuple[Trader, Account]:
        """Everything that needs the broker or the paper account, before a transaction begins."""
        trader = self._may_send(self._connections.broker(broker_id))
        if order.exchange not in trader.exchanges:
            taken = " and ".join(trader.exchanges)
            raise Refused("exchange", f"This broker takes orders for {taken} only.")
        # It also compares the books, if nobody has. Until then the account counts as halted.
        state, _, _ = await self._paper().look()
        check_state(state, order.side)
        broker, token = await self._connections.login(broker_id)
        asked_at = self._clock()
        # In this order: a sell that fills in between counts twice then, and never not at all.
        orders = await trader.orders(token)
        portfolio = await broker.portfolio(token)
        return trader, Account(token, asked_at, orders, portfolio)

    async def _check(
        self,
        session: AsyncSession,
        broker_id: str,
        order: LiveOrder,
        account: Account,
        *,
        sending: bool = False,
    ) -> None:
        self._may_send(self._connections.broker(broker_id))  # it may have changed meanwhile
        state, limits = await self._paper().gate(session)
        check_state(state, order.side)
        check_size(order, limits, self._max_usd)
        if sending:
            sent = await session.scalar(
                select(func.count(BrokerOrderRow.id)).where(  # of the whole organisation
                    BrokerOrderRow.sent_at > self._clock() - timedelta(seconds=1)
                )
            )
            if (sent or 0) >= limits.max_orders_per_second:
                raise Refused(
                    "orders_per_second",
                    "Too many orders at once. Wait a moment.",
                    429,
                    "too_many_requests",
                )
        unseen = await self._unseen(session, broker_id, account)
        if order.side == "SELL":
            check_holdings(order, account, unseen)
        else:
            check_cash(order, account, unseen)

    async def _unseen(
        self, session: AsyncSession, broker_id: str, account: Account
    ) -> list[BrokerOrderRow]:
        """Our orders that the broker's answers may not have in them yet."""
        rows = await session.scalars(
            select(BrokerOrderRow).where(
                BrokerOrderRow.owner_id == caller().owner,
                BrokerOrderRow.broker == broker_id,
                BrokerOrderRow.sent_at > self._clock() - _ORDER_LIVES,
                BrokerOrderRow.status != "rejected",
                or_(
                    BrokerOrderRow.status.in_(_LIVE),
                    BrokerOrderRow.sent_at >= account.asked_at - _CLOCKS,
                ),
            )
        )
        by_id, by_ours = by_ids(account.orders)
        return [
            row
            for row in rows
            if row.broker_order_id not in by_id and row.client_order_id not in by_ours
        ]

    # --- what became of them --------------------------------------------------------------------

    async def orders(self, broker_id: str) -> dict[str, Any]:
        """The newest ones, after asking the broker about those that aren't over. When it can't be
        asked, what was saved, and why."""
        only_a_person()
        note = None
        try:
            broker, token = await self._connections.login(broker_id)
            if (trader := self._traders.get(broker.id)) is not None:
                await self._bring_up(trader, token, await self._unfinished(broker_id))
        except (ApiError, BrokerError) as error:
            if broker_id not in self._traders and isinstance(error, ApiError):
                raise
            note = str(error)
        async with self._sessions() as session:
            rows = await session.scalars(
                select(BrokerOrderRow)
                .where(
                    *_mine(broker_id),
                    or_(
                        BrokerOrderRow.status != "draft",
                        BrokerOrderRow.expires_at > self._clock(),
                    ),
                )
                .order_by(BrokerOrderRow.created_at.desc(), BrokerOrderRow.id)
                .limit(_SHOWN)
            )
            shown = [self._shown(row) for row in rows]
        return {"orders": shown, "up_to_date": note is None, "note": note}

    async def cancel(self, broker_id: str, order_id: str) -> dict[str, Any]:
        """Also while trading is halted or orders are turned off: it only takes risk away."""
        only_a_person()
        row = await self._get(broker_id, order_id)
        if row.status == "draft":
            dropped, row = await self._drop(row), await self._get(broker_id, order_id)
            if dropped:
                return self._shown(row)
        if (status := self._status(row)) not in ("open", "unknown"):
            words = "is being sent" if status == "sending" else f"is {status} already"
            raise ApiError(409, "conflict", f"This order {words}, so it can't be cancelled.")
        broker, token = await self._connections.login(broker_id)
        trader = self._traders[broker.id]
        theirs = row.broker_order_id
        if theirs is None:
            found = await trader.find(token, row.client_order_id)
            if found is None:
                raise ApiError(409, "conflict", f"{broker.title} shows no such order. {_UNKNOWN}")
            theirs = found.order_id
        async with self._sessions.begin() as session:
            await self._note(session, "order.broker_cancel", _values(row))
        try:
            await trader.cancel(token, theirs)
        except OutcomeUnknown as error:
            raise ApiError(
                503, "outcome_unknown", f"{error} Look at the order before you cancel it again."
            ) from error
        with suppress(BrokerError):  # it was cancelled, and the next look says what became of it
            await self._bring_up(trader, token, [row])
        return await self._now(broker_id, order_id)

    async def _drop(self, row: BrokerOrderRow) -> bool:
        """Throw a draft away. False when it was confirmed first."""
        async with self._sessions.begin() as session:
            await self._note(session, "order.broker_cancel", _values(row))
            done = await session.scalar(
                update(BrokerOrderRow)
                .where(BrokerOrderRow.id == row.id, BrokerOrderRow.status == "draft")
                .values(status="cancelled")
                .returning(BrokerOrderRow.id)
            )
            if done is None:
                await session.rollback()
        return done is not None

    async def _unfinished(self, broker_id: str) -> Sequence[BrokerOrderRow]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(BrokerOrderRow)
                .where(*_mine(broker_id), BrokerOrderRow.status.in_(_LIVE))
                .order_by(BrokerOrderRow.sent_at.desc())
            )
            # One that is on its way right now gets its own answer.
            return [row for row in rows if self._status(row) != "sending"]

    async def _bring_up(self, trader: Trader, token: str, rows: Sequence[BrokerOrderRow]) -> None:
        if not rows:
            return
        by_id, by_ours = by_ids(await trader.orders(token))
        now = self._clock()
        missing = []
        for row in rows:
            found = by_id.get(row.broker_order_id) or by_ours.get(row.client_order_id)
            if found is not None:
                await self._take_over(row, found)
            elif row.sent_at is not None and row.sent_at > now - _LOOK_FOR:
                missing.append(row)
            elif row.status == "open":
                await self._settle(row, ("open",), {"status": "unknown", "message": _UNKNOWN})
        asked = missing[:_MOST_LOOKUPS]
        answers = await asyncio.gather(*(trader.find(token, r.client_order_id) for r in asked))
        for row, answer in zip(asked, answers, strict=True):
            if answer is not None:
                await self._take_over(row, answer)
            elif row.status == "sending":
                await self._settle(row, ("sending",), {"status": "unknown", "message": _UNKNOWN})

    async def _take_over(self, row: BrokerOrderRow, found: BrokerOrder) -> None:
        """Save what the broker says about an order. A word we don't know changes no status."""
        status = found.status
        if status == "unknown":
            status = "open" if row.status == "open" else "unknown"
        message = None
        if status == "rejected":
            message = found.broker_status or None
        elif status == "unknown":
            message = row.message or _UNKNOWN
        await self._settle(
            row,
            (row.status,),
            {
                "status": status,
                "filled_quantity": found.filled_quantity,
                "broker_order_id": found.order_id,
                "message": message,
            },
        )

    async def _settle(self, row: BrokerOrderRow, was: tuple[str, ...], new: dict[str, Any]) -> None:
        """Save it unless somebody else did. A new status goes in the audit log."""
        if all(getattr(row, name) == value for name, value in new.items()):
            return
        async with self._sessions.begin() as session:
            if new["status"] != row.status:
                await self._note(session, "order.broker_outcome", _values(row) | new)
            saved = await session.scalar(
                update(BrokerOrderRow)
                .where(BrokerOrderRow.id == row.id, BrokerOrderRow.status.in_(was))
                .values(**new)
                .returning(BrokerOrderRow.id)
            )
            if saved is None:
                await session.rollback()

    # --- rows -----------------------------------------------------------------------------------

    async def _get(self, broker_id: str, order_id: str) -> BrokerOrderRow:
        async with self._sessions() as session:
            row: BrokerOrderRow | None = await session.scalar(
                select(BrokerOrderRow).where(*_mine(broker_id), BrokerOrderRow.id == order_id)
            )
        if row is None:
            raise ApiError(404, "not_found", "There is no order with that id.")
        return row

    async def _now(self, broker_id: str, order_id: str) -> dict[str, Any]:
        return self._shown(await self._get(broker_id, order_id))

    def _status(self, row: BrokerOrderRow) -> str:
        if row.status == "sending" and row.sent_at is not None:
            return "sending" if row.sent_at > self._clock() - _LEFT_BEHIND else "unknown"
        return row.status

    def _shown(self, row: BrokerOrderRow) -> dict[str, Any]:
        status = self._status(row)
        return {
            **{name: getattr(row, name) for name in _SHOW},
            "price": f"{row.price:.2f}",
            "value": f"{row.quantity * row.price:.2f}",
            "status": status,
            "message": _UNKNOWN if status == "unknown" and not row.message else row.message,
        }

    async def _note(self, session: AsyncSession, action: str, values: dict[str, Any]) -> None:
        """What was ordered, never which account."""
        await self._audit.add(
            session,
            action,
            target=values["broker"],
            after={"broker_order": {name: values.get(name) for name in _AUDITED}},
        )

    async def _note_refusal(self, values: dict[str, Any], no: Refused) -> None:
        log.info("broker_order_refused", check=no.check)
        async with self._sessions.begin() as session:
            await self._audit.add(
                session,
                "order.broker_refused",
                target=values["broker"],
                after={"broker_order": {name: values.get(name) for name in _AUDITED}},
                reason=no.check,
            )


_AUDITED = ("id", "demo", "symbol", "exchange", "side", "quantity", "price", "status")
_SHOW = (
    *("id", "broker", "demo", "symbol", "exchange", "side", "quantity", "currency"),
    *("filled_quantity", "client_order_id", "broker_order_id"),
    *("created_at", "expires_at", "sent_at"),
)


def _values(row: BrokerOrderRow) -> dict[str, Any]:
    return {name: getattr(row, name) for name in ("broker", *_AUDITED)}


def _mine(broker_id: str) -> tuple[Any, ...]:
    return BrokerOrderRow.owner_id == caller().owner, BrokerOrderRow.broker == broker_id
