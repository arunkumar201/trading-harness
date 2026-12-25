"""Sends saved orders to an execution adapter, and saves what the adapter reports.

An order is saved as SUBMITTED before the adapter gets it. What comes back waits in memory until
it is saved, in order, so a database that is away for a moment loses nothing. After a crash the
adapter is asked what became of each SUBMITTED order. It is never sent a second time.

The app doesn't start this: it is for an adapter with a life of its own. ``core`` fills orders at
daily closes, and at sample prices during the day through ``PaperAccount.match``, which can still
refuse a fill that a limit forbids.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from datetime import datetime, timedelta
from functools import partial
from typing import Any

import structlog
from harness.calendar import IST
from harness.domain import Clock, InstrumentId, Quality, Quantity, Quote
from harness.execution import ExecutionAdapter, ExecutionEvent
from harness.orders import WORKING, Order, OrderState
from harness.paper import PaperAccount

from harness_api.core.points import reach
from harness_api.paper import PaperService

log = structlog.get_logger("harness_api.core")

_USABLE = frozenset({Quality.OK, Quality.SIMULATED})
Step = Callable[[PaperAccount], None]


class Execution:
    """Call it from one task only: ``core`` does so from its command loop."""

    def __init__(
        self,
        paper: PaperService,
        adapter: ExecutionAdapter,
        clock: Clock,
        *,
        fresh_for: timedelta = timedelta(minutes=1),
    ) -> None:
        self._paper = paper
        self._adapter = adapter
        self._clock = clock
        self._fresh_for = fresh_for
        self._newest: dict[InstrumentId, Quote] = {}
        self._waiting: set[str] = set()  # orders the adapter has
        self._owed: deque[Step] = deque()  # what happened and isn't saved yet
        self._seen_version = 0
        paper.prepare = self._prepare

    def see(self, quote: Quote) -> None:
        """Remember a price. Safe at any time, also before recovery has finished."""
        if quote.quality not in _USABLE:
            return
        before = self._newest.get(quote.instrument_id)
        if before is None or (quote.received_ts, quote.sequence) > (
            before.received_ts,
            before.sequence,
        ):
            self._newest[quote.instrument_id] = quote

    def fresh(self) -> dict[str, Quote]:
        """The newest trade of each symbol, without those that are too old to act on."""
        oldest = self._clock() - self._fresh_for
        quotes = list(self._newest.values())  # a copy: ``see`` may add one meanwhile
        return {q.instrument_id.key: q for q in quotes if q.received_ts >= oldest}

    def now(self) -> datetime:
        return self._clock()

    def _prepare(self, account: PaperAccount) -> None:
        # Runs in the thread that changes the account, while the command loop waits for it.
        newest = max((q.exchange_ts for q in list(self._newest.values())), default=None)
        account.use_trades(
            {symbol: q.last for symbol, q in self.fresh().items()},
            None if newest is None else newest.astimezone(IST).date(),
        )

    async def on_trade(self, quote: Quote, quantity: Quantity | None) -> None:
        """Match one trade with the waiting orders, and save what it did."""
        self.see(quote)
        await self.sync()  # first, so a cancelled order can't fill
        self._owe(self._adapter.on_quote(quote, quantity))
        await self._save()

    async def expire(self) -> None:
        self._owe(self._adapter.expire())
        await self._save()

    async def sync(self) -> None:
        """Save what is owed, then give the adapter the orders and cancels that were saved."""
        await self._save()
        while (saved := self._paper.saved) is not None and saved[0] != self._seen_version:
            self._seen_version = saved[0]
            self._tell_adapter(saved[1])
            await self._save()  # this makes a new version when an answer was saved

    def _tell_adapter(self, state: Mapping[str, Any]) -> None:
        stopped = state["trading_state"]["state"] == "HALTED"
        wanted = {}
        for saved in state["orders"]:
            at = OrderState(saved["state"])
            if at in WORKING or at is OrderState.SUBMITTED:
                wanted[saved["id"]] = saved
        for order_id in self._waiting - wanted.keys():
            self._waiting.discard(order_id)
            with suppress(LookupError):  # it has just filled or expired
                self._adapter.cancel(order_id)
        for order_id, saved in wanted.items():
            if order_id in self._waiting:
                continue
            new = saved["state"] == OrderState.SUBMITTED
            if new and stopped:  # trading stopped before it went out
                self._owed.append(partial(PaperAccount.settle, order_id=order_id, record=None))
                continue
            self._waiting.add(order_id)  # first: if this fails, it may still have got there
            if new or self._adapter.find(order_id) is None:
                self._adapter.submit(Order.from_state(saved))
            reach("after_submit")
            if new:
                self._owed.append(partial(PaperAccount.accept_order, order_id=order_id))

    async def recover(self) -> int:
        """Settle every order whose answer was lost, then hand the waiting ones to the adapter.

        Returns how many were settled.
        """

        def settle(account: PaperAccount) -> int:
            lost = account.unproven
            for order in lost:
                record = self._adapter.find(order.id)
                log.warning("order_settled", order_id=order.id, found=record is not None)
                account.settle(order.id, record)
            return len(lost)

        settled = await self._paper.apply(settle, "order.settle")
        await self.sync()
        return settled

    def _owe(self, reports: Sequence[ExecutionEvent]) -> None:
        self._owed.extend(partial(PaperAccount.book, report=report) for report in reports)

    async def _save(self) -> None:
        if not self._owed:
            return
        steps = tuple(self._owed)

        def book(account: PaperAccount) -> None:
            for step in steps:
                step(account)

        await self._paper.apply(book, "order.report")
        # Only now: after an error they are tried again, and one already saved changes nothing.
        for _ in steps:
            self._owed.popleft()


__all__ = ["Execution"]
