"""Orders, fills, the ledger and positions as rows, written with the account that they come from.

``PaperService`` saves the account, its events, the outbox and the audit row in one transaction.
Here the same events also become rows of the order tables, in that same transaction. So a crash
leaves all of it or nothing.

``accounts.version`` is the version of the saved account that the rows match. Where another writer
saved in between, as the API does when it isn't sent through ``core``, the missing events are read
from ``domain_events`` first.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from harness.domain import InstrumentId
from harness.events import DomainEvent, stable_id
from harness.ledger import POSITION, Balances, Entry, Ledger
from harness.markets import currency_of
from harness.orders import WORKING, Order, OrderState
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.core.document import whole
from harness_api.db import (
    AccountRow,
    DomainEventRow,
    FillRow,
    LedgerEntryRow,
    LedgerLineRow,
    OrderEventRow,
    OrderRow,
    PaperAccountRow,
    PositionRow,
)

OPENING = "OPENING"
"""Kind of the ledger entries that hold what an account had when its rows began."""
_ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class _Event:
    id: str
    type: str
    payload: Mapping[str, Any]
    at: datetime
    trace_id: str | None


class Repository:
    def __init__(self, account_id: str) -> None:
        self.account_id = account_id

    async def save(
        self,
        session: AsyncSession,
        version: int,
        before: Mapping[str, Any] | None,
        after: Mapping[str, Any],
        events: Iterable[DomainEvent],
        trace_id: str | None,
    ) -> None:
        """Add the rows of one change, which made ``version`` out of ``before``."""
        if before is None:
            await self._open(session, 0, after, Ledger.from_state(after["ledger"]).opening, 0)
        else:
            await self.catch_up(session, version - 1, before)
        await self._add(session, [_Event(e.id, e.type, e.payload, e.at, trace_id) for e in events])
        await self._mark(session, version)

    async def placed(self, session: AsyncSession, key: str) -> Order | None:
        """The order placed with this idempotency key, however long ago."""
        saved = await session.scalar(
            select(OrderEventRow.payload)
            .join(OrderRow, OrderRow.id == OrderEventRow.order_id)
            .where(OrderRow.account_id == self.account_id, OrderRow.idempotency_key == key)
            .order_by(OrderEventRow.sequence.desc())
            .limit(1)
        )
        return None if saved is None else Order.from_state(saved["order"])

    async def level(self, session: AsyncSession) -> Mapping[str, Any] | None:
        """Bring the rows up to the saved account, and return it whole. None if there is none."""
        account = (
            await session.execute(
                select(PaperAccountRow.version, PaperAccountRow.state).where(
                    PaperAccountRow.id == self.account_id
                )
            )
        ).one_or_none()
        if account is None:
            return None
        state = await whole(session, self.account_id, account.state)
        known = await session.scalar(
            select(AccountRow.version).where(AccountRow.id == self.account_id)
        )
        if known != account.version:
            await self.catch_up(session, account.version, state)
        return state

    async def catch_up(self, session: AsyncSession, version: int, state: Mapping[str, Any]) -> None:
        """Bring the rows to ``version`` of the account, which is saved as ``state``."""
        known = await session.scalar(
            select(AccountRow.version).where(AccountRow.id == self.account_id).with_for_update()
        )
        if known is None:
            ledger = Ledger.from_state(state["ledger"])
            await self._open(session, version, state, ledger.replay()[0], ledger.next_sequence - 1)
            return
        if known == version:
            return
        missed = await session.scalars(
            select(DomainEventRow)
            .where(
                DomainEventRow.account_id == self.account_id,
                DomainEventRow.account_version > known,
                DomainEventRow.account_version <= version,
            )
            .order_by(DomainEventRow.seq)
        )
        await self._add(
            session, [_Event(e.id, e.type, e.payload, e.at, e.trace_id) for e in missed]
        )
        await self._mark(session, version)

    async def _mark(self, session: AsyncSession, version: int) -> None:
        await session.execute(
            update(AccountRow).where(AccountRow.id == self.account_id).values(version=version)
        )

    async def _open(
        self,
        session: AsyncSession,
        version: int,
        state: Mapping[str, Any],
        balances: Balances,
        last_entry: int,
    ) -> None:
        """Start the rows from an account that may have a past: its balances and waiting orders.

        What happened before stays in ``domain_events``.
        """
        now = datetime.now(UTC)
        await session.execute(
            insert(AccountRow).values(
                id=self.account_id, name="Paper", created_at=now, version=version
            )
        )
        # One balanced entry for each holding, because an entry names one instrument, and one for
        # the rest of each currency. They get numbers up to ``last_entry``, so the next fill
        # follows on.
        held = {s: balances.get(POSITION + s, currency_of(s)) for s in sorted(balances.shares)}
        openings: list[tuple[str, str | None, int, dict[str, Decimal]]] = []
        for currency in balances.currencies:
            accounts = balances.of(currency)
            rest = {a: v for a, v in accounts.items() if not a.startswith(POSITION)}
            costs = (cost for s, cost in held.items() if currency_of(s) == currency)
            rest["capital"] = rest.get("capital", _ZERO) + sum(costs, _ZERO)
            openings.append((currency, None, 0, rest))
        openings += [
            (
                currency_of(symbol),
                symbol,
                balances.shares[symbol],
                {POSITION + symbol: cost, "capital": -cost},
            )
            for symbol, cost in held.items()
        ]
        for back, (currency, symbol, shares, lines) in enumerate(openings):
            await self._entry(
                session,
                id=stable_id(self.account_id, "opening", back),
                sequence=last_entry - back,
                kind=OPENING,
                on=date.fromisoformat(state["session"]),
                at=now,
                lines=lines,
                currency=currency,
                symbol=symbol,
                shares=shares,
            )
        for symbol, cost in held.items():
            await self._move(
                session, symbol, balances.shares[symbol], cost, currency_of(symbol), now
            )
        for order in state["orders"]:
            if version and OrderState(order["state"]) in WORKING | {OrderState.UNKNOWN}:
                await self._order(session, order, now)

    async def _add(self, session: AsyncSession, events: Iterable[_Event]) -> None:
        for event in events:
            order, entry = event.payload.get("order"), event.payload.get("entry")
            if order is not None:
                await self._order(session, order, event.at)
                step = select(func.coalesce(func.max(OrderEventRow.sequence), 0) + 1).where(
                    OrderEventRow.order_id == order["id"]
                )
                await session.execute(
                    insert(OrderEventRow).values(
                        order_id=order["id"],
                        sequence=step.scalar_subquery(),
                        event_id=event.id,
                        type=event.type,
                        payload=dict(event.payload),
                        trace_id=event.trace_id,
                        at=event.at,
                    )
                )
            if entry is not None:
                await self._post(session, event.id, Entry.from_state(entry))

    async def _order(self, session: AsyncSession, order: Mapping[str, Any], at: datetime) -> None:
        changed = await session.execute(
            update(OrderRow)
            .where(OrderRow.id == order["id"])
            .values(
                state=order["state"],
                quantity=order["quantity"],
                limit_price=_decimal(order["price"]),
                trigger_price=_decimal(order["trigger_price"]),
                filled_quantity=order["filled_quantity"],
                updated_at=at,
            )
            .returning(OrderRow.id)
        )
        if changed.first() is not None:
            return
        await session.execute(
            insert(OrderRow).values(
                id=order["id"],
                account_id=self.account_id,
                idempotency_key=order["client_order_id"] or order["id"],
                instrument_id=InstrumentId.of(order["symbol"]),
                side=order["side"],
                order_type=order["order_type"],
                quantity=order["quantity"],
                limit_price=_decimal(order["price"]),
                trigger_price=_decimal(order["trigger_price"]),
                state=order["state"],
                filled_quantity=order["filled_quantity"],
                created_at=datetime.fromisoformat(order["placed_at"]),
                updated_at=at,
            )
        )

    async def _post(self, session: AsyncSession, event_id: str, entry: Entry) -> None:
        fill, symbol, shares = entry.fill, entry.symbol, entry.shares
        if fill is not None:
            symbol, shares = fill.symbol, fill.quantity if fill.side == "BUY" else -fill.quantity
            await session.execute(
                insert(FillRow).values(
                    id=fill.fill_id,
                    order_id=fill.order_id,
                    quantity=fill.quantity,
                    price=fill.price,
                    charges=fill.charges,
                    currency=fill.currency,
                    at=entry.at,
                )
            )
        await self._entry(
            session,
            id=event_id,  # the event that is behind it
            sequence=entry.sequence,
            kind=entry.kind,
            on=entry.session,
            at=entry.at,
            lines=entry.postings,
            currency=entry.currency,
            fill_id=None if fill is None else fill.fill_id,
            symbol=symbol,
            shares=shares,
            operator=entry.operator,
            reason=entry.reason,
        )
        costs = {
            account.removeprefix(POSITION): amount
            for account, amount in entry.postings.items()
            if account.startswith(POSITION)
        }
        if symbol is not None:
            costs.setdefault(symbol, _ZERO)
        for name, cost in costs.items():
            moved = shares if name == symbol else 0
            await self._move(session, name, moved, cost, entry.currency, entry.at)

    async def _entry(
        self,
        session: AsyncSession,
        *,
        id: str,
        sequence: int,
        kind: str,
        on: date,
        at: datetime,
        lines: Mapping[str, Decimal],
        currency: str,
        symbol: str | None,
        shares: int,
        fill_id: str | None = None,
        operator: str | None = None,
        reason: str | None = None,
    ) -> None:
        await session.execute(
            insert(LedgerEntryRow).values(
                id=id,
                account_id=self.account_id,
                sequence=sequence,
                kind=kind,
                session=on,
                fill_id=fill_id,
                instrument_id=None if symbol is None else InstrumentId.of(symbol),
                shares=shares,
                currency=currency,
                operator=operator,
                reason=reason,
                at=at,
            )
        )
        if lines:
            await session.execute(
                insert(LedgerLineRow),
                [
                    {"entry_id": id, "ledger_account": account, "amount": amount}
                    for account, amount in lines.items()
                ],
            )

    async def _move(
        self,
        session: AsyncSession,
        symbol: str,
        shares: int,
        cost: Decimal,
        currency: str,
        at: datetime,
    ) -> None:
        """Add to a holding. By the difference, so that a wrong row stays wrong and is found."""
        mine = (
            PositionRow.account_id == self.account_id,
            PositionRow.instrument_id == InstrumentId.of(symbol),
        )
        left = await session.scalar(
            update(PositionRow)
            .where(*mine)
            .values(
                quantity=PositionRow.quantity + shares,
                cost=PositionRow.cost + cost,
                updated_at=at,
            )
            .returning(PositionRow.quantity)
        )
        if left is None:
            await session.execute(
                insert(PositionRow).values(
                    account_id=self.account_id,
                    instrument_id=InstrumentId.of(symbol),
                    quantity=shares,
                    cost=cost,
                    currency=currency,
                    updated_at=at,
                )
            )
        elif left == 0:
            await session.execute(delete(PositionRow).where(*mine))


def _decimal(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


__all__ = ["OPENING", "Repository"]
