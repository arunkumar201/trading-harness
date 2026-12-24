"""Simulated fills from trades that happen after an order is accepted. Reaches no broker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from oq_core.calendar import NSE_CLOSE, NSE_OPEN

from harness.calendar import IST, SessionCalendar
from harness.domain import Clock, InstrumentId, Price, Quality, Quantity, Quote, as_utc
from harness.execution.adapter import (
    BlockedFill,
    ExecutionEvent,
    OrderExpired,
    OrderFilled,
    OrderTriggered,
    VenueOrder,
)
from harness.execution.rules import Answer, Ask, BlockReason, FillRules, market_price
from harness.ledger import fill_id
from harness.money import exact
from harness.orders import Order, OrderState, Side
from harness.risk import RiskLimits

_TAKEN = frozenset(
    {
        OrderState.INITIALIZED,
        OrderState.SUBMITTED,
        OrderState.ACCEPTED,
        OrderState.PARTIALLY_FILLED,
    }
)


@dataclass(slots=True)
class _Waiting:
    """The adapter's own copy of what changes, because the core changes its ``Order`` itself."""

    order_id: str
    instrument_id: InstrumentId
    side: Side
    limit: Decimal | None
    trigger: Decimal | None
    """None once it has traded."""
    filled: int
    remaining: int
    accepted_at: datetime
    opens_at: datetime
    expires_at: datetime
    blocked: set[BlockReason] = field(default_factory=set)
    """Reasons already reported."""


class PaperExecution:
    """An ``ExecutionAdapter`` for NSE day orders.

    * An order fills only from a trade made, and received, after it was accepted. A trade that
      triggers a stop order doesn't fill it: the next one can.
    * Market orders pay ``slippage_bps``. Limit orders fill at the traded price when that is at
      their limit or better, never at a worse one.
    * One trade fills no more shares than it had, shared by the waiting orders in the order they
      came. When its quantity isn't known, orders fill in full.
    * A stale or suspect price, a repeated trade and one older than the last are ignored.
    * Orders expire at the close of the session they were placed for.
    * ``rules`` can hold a fill back, make it smaller or change a market order's price, as
      ``IndianMarketRules`` does. ``take_blocked`` tells why.

    ``submit`` and ``cancel`` take effect at once. Nothing is saved: after a restart, submit the
    orders that still wait to a new adapter, which goes on from their filled quantity. ``tick``
    gives a symbol's price step, such as ``account.limits.tick``.
    """

    def __init__(
        self,
        clock: Clock,
        *,
        slippage_bps: float | Decimal = 5,
        tick: Callable[[str], Decimal] | None = None,
        calendar: SessionCalendar | None = None,
        rules: FillRules | None = None,
    ) -> None:
        if not 0 <= slippage_bps < 10_000:
            raise ValueError("slippage_bps must be between 0 and 10000")
        self._clock = clock
        self._slippage_bps = exact(slippage_bps)
        self._tick = tick or RiskLimits().tick
        # In a year with no holiday list, an order may expire on a holiday. It never lives longer.
        self._calendar = calendar or SessionCalendar(assume_weekdays=True)
        self._rules = rules
        self._blocked: list[BlockedFill] = []
        self._waiting: dict[str, _Waiting] = {}
        # The same ones by stock, oldest first, so that a trade looks only at its own.
        self._of_stock: dict[InstrumentId, dict[str, _Waiting]] = {}
        self._taken: dict[str, VenueOrder] = {}
        self._newest: dict[InstrumentId, tuple[datetime, int]] = {}

    def submit(self, order: Order) -> None:
        if order.id in self._taken:
            return
        if order.state not in _TAKEN:
            raise ValueError(f"order {order.id} is {order.state} and can't be submitted")
        opens_at, expires_at = self._session_of(order.placed_at)
        self._waiting[order.id] = waiting = _Waiting(
            order_id=order.id,
            instrument_id=InstrumentId.of(order.symbol),
            side=order.side,
            limit=order.price,
            trigger=None if order.triggered else order.trigger_price,
            filled=order.filled_quantity,
            remaining=order.remaining,
            # Never before it was placed, or a price known by then could fill it.
            accepted_at=max(as_utc(self._clock()), as_utc(order.placed_at)),
            opens_at=opens_at,
            expires_at=expires_at,
        )
        self._of_stock.setdefault(waiting.instrument_id, {})[order.id] = waiting
        partly = OrderState.PARTIALLY_FILLED if order.filled_quantity else OrderState.ACCEPTED
        self._taken[order.id] = VenueOrder(state=partly)

    def cancel(self, order_id: str) -> None:
        if order_id not in self._waiting:
            raise LookupError(f"no order {order_id} is waiting")
        self._drop(order_id)
        self._note(order_id, OrderState.CANCELED)

    def find(self, order_id: str) -> VenueOrder | None:
        """Like the rest of this class, it forgets everything when the process ends."""
        return self._taken.get(order_id)

    def _drop(self, order_id: str) -> None:
        waiting = self._waiting.pop(order_id)
        others = self._of_stock[waiting.instrument_id]
        del others[order_id]
        if not others:
            del self._of_stock[waiting.instrument_id]

    def _note(self, order_id: str, state: OrderState, *fills: OrderFilled) -> None:
        before = self._taken[order_id].fills
        self._taken[order_id] = VenueOrder(state=state, fills=(*before, *fills))

    def on_quote(self, quote: Quote, quantity: Quantity | None = None) -> list[ExecutionEvent]:
        # Fills first: a trade from just before the close may arrive just after it.
        return [*self._match(quote, quantity), *self.expire()]

    def take_blocked(self) -> list[BlockedFill]:
        """What the rules held back since the last call: one for each order and reason."""
        blocked, self._blocked = self._blocked, []
        return blocked

    def expire(self) -> list[ExecutionEvent]:
        """End the orders whose session is over. Call it after the close, when no trade comes."""
        now = as_utc(self._clock())
        over = [w for w in self._waiting.values() if w.expires_at <= now]
        for waiting in over:
            self._drop(waiting.order_id)
            self._note(waiting.order_id, OrderState.EXPIRED)
        return [OrderExpired(order_id=w.order_id, at=w.expires_at) for w in over]

    def _match(self, quote: Quote, quantity: Quantity | None) -> list[ExecutionEvent]:
        if quote.quality in (Quality.STALE, Quality.SUSPECT):
            return []
        # A trade can't happen after it is received, so the earlier time is the one to trust.
        known_at = min(quote.exchange_ts, quote.received_ts)
        newest = self._newest.get(quote.instrument_id)
        if newest is not None and (known_at, quote.sequence) <= newest:
            return []
        self._newest[quote.instrument_id] = (known_at, quote.sequence)
        if self._rules is not None:
            self._rules.traded(quote.instrument_id, known_at, quantity)
        events: list[ExecutionEvent] = []
        left = quantity
        for w in list(self._of_stock.get(quote.instrument_id, {}).values()):
            if known_at <= w.accepted_at or not w.opens_at <= known_at < w.expires_at:
                continue
            buying = w.side == "BUY"
            if w.trigger is not None:
                if quote.last >= w.trigger if buying else quote.last <= w.trigger:
                    w.trigger = None
                    events.append(OrderTriggered(order_id=w.order_id, at=quote.exchange_ts))
                continue
            if w.limit is not None and (quote.last > w.limit if buying else quote.last < w.limit):
                continue
            ask = Ask(
                order_id=w.order_id,
                instrument_id=w.instrument_id,
                side=w.side,
                at=known_at,
                last=quote.last,
                shares=w.remaining if left is None else min(w.remaining, left),
                tick=self._tick(w.instrument_id.symbol),
                slippage_bps=self._slippage_bps if w.limit is None else None,
            )
            answer = _plain(ask) if self._rules is None else self._rules.answer(ask)
            if answer.reason is not None and answer.reason not in w.blocked:
                w.blocked.add(answer.reason)
                self._blocked.append(
                    BlockedFill(order_id=w.order_id, at=quote.exchange_ts, reason=answer.reason)
                )
            shares = answer.shares
            if shares == 0:
                continue
            fill = OrderFilled(
                order_id=w.order_id,
                at=quote.exchange_ts,
                fill_id=fill_id(w.order_id, w.filled),
                quantity=Quantity(shares),
                price=Price(answer.price),
            )
            events.append(fill)
            w.filled += shares
            w.remaining -= shares
            done = w.remaining == 0
            self._note(w.order_id, OrderState.FILLED if done else OrderState.PARTIALLY_FILLED, fill)
            if left is not None:
                left = Quantity(left - shares)
            if done:
                self._drop(w.order_id)
        return events

    def _session_of(self, placed_at: datetime) -> tuple[datetime, datetime]:
        """Opening and closing time of the session an order placed then is for, in UTC."""
        local = as_utc(placed_at).astimezone(IST)
        day = local.date()
        if local.time() >= NSE_CLOSE or not self._calendar.is_session(day):
            day = self._calendar.next_session(day)
        opens, closes = (datetime.combine(day, at, IST) for at in (NSE_OPEN, NSE_CLOSE))
        return as_utc(opens), as_utc(closes)


def _plain(ask: Ask) -> Answer:
    """Without rules an order takes all it can get."""
    if ask.slippage_bps is None:
        return Answer(ask.shares, ask.last)
    return Answer(ask.shares, market_price(ask.last, ask.side, ask.slippage_bps, ask.tick))


__all__ = ["PaperExecution"]
