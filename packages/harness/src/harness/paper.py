"""A paper trading account for delivery (CNC) equity. Nothing here can reach a real broker.

It uses the copied ``oq_broker`` audit log and kill switch, and the ``oq_backtest`` charges. The
order book is our own, because the copied one ignores cash, charges, holdings and triggers.

How it behaves:

* Prices are daily closes. An order is tried against the latest close when placed. If it doesn't
  fill, it is tried again at the close of each later session, until it fills or is cancelled.
* Market orders pay slippage, rounded to the next tick against you. Limits never fill worse than
  the limit. An order fills in full or not at all.
* Shares bought in a session can't be sold until the next session (T+1). Shares and cash promised
  to waiting orders can't be used twice.
* Money is ``Decimal`` rupees rounded to paise. Floats appear only in what callers see.
* At every moment ``cash + cost of holdings + charges paid - realised profit = starting cash``.

The kill switch blocks every new order, including sells that would lower risk, and cancels the
waiting ones. A stop that lets some orders through is hard to trust, and a person who wants to exit
can release it first. While the day's loss is over the limit, the next order engages it again.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any, Literal, cast
from uuid import uuid4

from oq_backtest.costs import compute_costs, resolve_config
from oq_broker.compliance import AuditLog, KillSwitch
from pydantic import BaseModel, ConfigDict, Field, model_validator

from harness.market import MarketDataProvider
from harness.tools import ToolError, ToolInput

Side = Literal["BUY", "SELL"]
OrderType = Literal["MARKET", "LIMIT", "SL", "SL-M"]
Status = Literal["OPEN", "PARTIAL", "COMPLETE", "CANCELLED", "REJECTED"]

PAISE = Decimal("0.01")
TICK = Decimal("0.05")
ZERO = Decimal("0.00")
KEEP_ORDERS = 1000
SHOW_ORDERS = 100
STATE_VERSION = 1


class RiskLimits(BaseModel):
    """Checked before every order. The defaults suit an account of 10 lakh rupees."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_order_value: float = Field(default=200_000, gt=0, description="INR in one order.")
    max_position_pct: float = Field(
        default=25, gt=0, le=100, description="Largest share of equity in one stock, in percent."
    )
    max_open_positions: int = Field(default=10, ge=1, description="Stocks held at once.")
    max_daily_loss: float = Field(
        default=30_000, gt=0, description="INR lost in one session before trading stops."
    )


class OrderTicket(ToolInput):
    """An order to simulate."""

    symbol: str = Field(min_length=1, max_length=32, description="Stock symbol.")
    side: Side = Field(description="BUY or SELL. Only shares already held can be sold.")
    quantity: int = Field(ge=1, le=10_000_000, description="Number of shares.")
    order_type: OrderType = Field(
        default="MARKET",
        description="MARKET fills at the latest close. LIMIT waits for price. SL waits for "
        "trigger_price, then acts as LIMIT. SL-M waits for trigger_price, then acts as MARKET.",
    )
    price: float | None = Field(
        default=None,
        gt=0,
        le=10_000_000,
        allow_inf_nan=False,
        description="Limit price in INR. Needed for LIMIT and SL, left out otherwise.",
    )
    trigger_price: float | None = Field(
        default=None,
        gt=0,
        le=10_000_000,
        allow_inf_nan=False,
        description="Trigger price in INR. Needed for SL and SL-M, left out otherwise.",
    )
    client_order_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description="Optional id of your own. Sending the same id again returns the first order "
        "instead of placing another.",
    )

    @model_validator(mode="after")
    def _prices_match_type(self) -> OrderTicket:
        for name, needed_by in (("price", ("LIMIT", "SL")), ("trigger_price", ("SL", "SL-M"))):
            given = getattr(self, name) is not None
            if given != (self.order_type in needed_by):
                verb = "doesn't take" if given else "needs"
                raise ValueError(f"a {self.order_type} order {verb} {name}")
        if self.price is not None and self.trigger_price is not None:
            wrong = (
                self.price < self.trigger_price
                if self.side == "BUY"
                else self.price > self.trigger_price
            )
            if wrong:
                word = "below" if self.side == "BUY" else "above"
                raise ValueError(f"a {self.side} SL order can't have price {word} trigger_price")
        return self


class OrderView(BaseModel):
    id: str
    symbol: str
    side: Side
    quantity: int
    filled_quantity: int
    order_type: OrderType
    price: float | None
    trigger_price: float | None
    status: Status
    average_price: float | None
    charges: float
    reason: str | None
    placed_at: datetime


class PositionView(BaseModel):
    symbol: str
    quantity: int
    average_price: float
    last_price: float
    market_value: float
    unrealised_pnl: float
    sellable_quantity: int


class KillSwitchView(BaseModel):
    engaged: bool
    reason: str | None


class AccountSnapshot(BaseModel):
    """The whole account. ``realised_pnl`` and ``unrealised_pnl`` are before charges."""

    cash: float
    equity: float
    starting_cash: float
    realised_pnl: float
    unrealised_pnl: float
    charges_paid: float
    positions: list[PositionView]
    orders: list[OrderView]
    limits: RiskLimits
    kill_switch: KillSwitchView
    synthetic: bool
    as_of: date


@dataclass(slots=True)
class _Order:
    id: str
    symbol: str
    side: Side
    quantity: int
    order_type: OrderType
    price: Decimal | None
    trigger_price: Decimal | None
    client_order_id: str | None
    placed_at: datetime
    status: Status = "OPEN"
    triggered: bool = False
    average_price: Decimal | None = None
    charges: Decimal = ZERO
    reason: str | None = None

    def view(self) -> OrderView:
        return OrderView(
            id=self.id,
            symbol=self.symbol,
            side=self.side,
            quantity=self.quantity,
            filled_quantity=self.quantity if self.status == "COMPLETE" else 0,
            order_type=self.order_type,
            price=_float(self.price),
            trigger_price=_float(self.trigger_price),
            status=self.status,
            average_price=_float(self.average_price),
            charges=float(self.charges),
            reason=self.reason,
            placed_at=self.placed_at,
        )


@dataclass(slots=True)
class _Position:
    quantity: int = 0
    cost: Decimal = ZERO
    last_price: Decimal = ZERO
    bought_this_session: int = 0

    @property
    def value(self) -> Decimal:
        return self.last_price * self.quantity


class _Refused(Exception):
    """An order the account won't take. The message is shown to the user."""


@dataclass(slots=True)
class _Book:
    cash: Decimal
    session: date
    day_start_equity: Decimal
    realised: Decimal = ZERO
    charges: Decimal = ZERO
    positions: dict[str, _Position] = field(default_factory=dict)
    orders: dict[str, _Order] = field(default_factory=dict)


class PaperAccount:
    """One simulated account that takes its prices from ``provider``.

    Methods never await, so calls from one event loop can't interleave. Don't share an account
    between threads without a lock.
    """

    def __init__(
        self,
        provider: MarketDataProvider,
        starting_cash: float | Decimal = 1_000_000,
        limits: RiskLimits | None = None,
        *,
        costs: str = "zerodha",
        slippage_bps: float = 5.0,
        audit: AuditLog | None = None,
    ) -> None:
        if not math.isfinite(starting_cash) or starting_cash <= 0:
            raise ValueError("starting_cash must be above 0")
        if not 0 <= slippage_bps < 10_000:
            raise ValueError("slippage_bps must be between 0 and 10000")
        self._provider = provider
        self._limits = limits or RiskLimits()
        self._cost_name = costs
        self._costs = resolve_config(costs)
        self._slippage = Decimal(str(slippage_bps)) / 10_000
        self.starting_cash = _money(starting_cash)
        self.audit = audit if audit is not None else AuditLog()
        self._kill = KillSwitch(audit=self.audit)
        self._book = _Book(
            cash=self.starting_cash,
            session=provider.last_session(),
            day_start_equity=self.starting_cash,
        )
        self._by_client_id: dict[str, str] = {}

    # --- what callers use -----------------------------------------------------------------------

    @property
    def provider(self) -> MarketDataProvider:
        return self._provider

    @property
    def limits(self) -> RiskLimits:
        return self._limits

    def place_order(self, ticket: OrderTicket) -> OrderView:
        """Place an order. A refused order comes back as REJECTED with a reason."""
        self.refresh()
        if ticket.client_order_id in self._by_client_id:
            return self._book.orders[self._by_client_id[ticket.client_order_id]].view()
        symbol = ticket.symbol.strip().upper()
        last = self._last_price(symbol)
        order = _Order(
            id=f"paper-{uuid4().hex[:12]}",
            symbol=symbol,
            side=ticket.side,
            quantity=ticket.quantity,
            order_type=ticket.order_type,
            price=None if ticket.price is None else _money(ticket.price),
            trigger_price=None if ticket.trigger_price is None else _money(ticket.trigger_price),
            client_order_id=ticket.client_order_id,
            placed_at=datetime.now(UTC),
        )
        try:
            self._check(order, last)
        except _Refused as exc:
            order.status, order.reason = "REJECTED", str(exc)
        self._remember(order)
        self._record("order.rejected" if order.reason else "order.placed", order)
        if order.status == "OPEN":
            self._try_fill(order, last)
            self._check_daily_loss()
        return order.view()

    def cancel_order(self, order_id: str) -> OrderView:
        """Cancel a waiting order. An order that is already finished is an error."""
        self.refresh()
        order = self._book.orders.get(order_id)
        if order is None:
            raise ToolError(f"There is no paper order with the id {order_id}.")
        if order.status != "OPEN":
            raise ToolError(f"That order is already {order.status.lower()}.")
        self._cancel(order, "Cancelled by you.")
        return order.view()

    def set_kill_switch(self, engaged: bool, reason: str | None = None) -> AccountSnapshot:
        """Stop all paper trading, or allow it again."""
        self.refresh()
        if engaged:
            self._engage(reason or "Stopped by you.")
        else:
            self._kill.reset(operator=reason or "user")
        return self.snapshot()

    def snapshot(self) -> AccountSnapshot:
        self.refresh()
        book = self._book
        positions = [
            PositionView(
                symbol=symbol,
                quantity=p.quantity,
                average_price=float(_money(p.cost / p.quantity)),
                last_price=float(p.last_price),
                market_value=float(p.value),
                unrealised_pnl=float(p.value - p.cost),
                sellable_quantity=self._sellable(symbol),
            )
            for symbol, p in sorted(book.positions.items())
        ]
        newest = list(book.orders.values())[::-1]
        shown = [o for i, o in enumerate(newest) if i < SHOW_ORDERS or o.status == "OPEN"]
        return AccountSnapshot(
            cash=float(book.cash),
            equity=float(self._equity()),
            starting_cash=float(self.starting_cash),
            realised_pnl=float(book.realised),
            unrealised_pnl=float(sum((p.value - p.cost for p in book.positions.values()), ZERO)),
            charges_paid=float(book.charges),
            positions=positions,
            orders=[o.view() for o in shown],
            limits=self._limits,
            kill_switch=KillSwitchView(engaged=self._kill.engaged, reason=self._kill.reason),
            synthetic=self._provider.synthetic,
            as_of=book.session,
        )

    def refresh(self) -> None:
        """Move to the provider's newest session, one session at a time.

        Each step settles shares, marks prices, tries waiting orders and checks the day's loss.
        """
        book = self._book
        newest = self._provider.last_session()
        if newest <= book.session:
            return
        waiting = {o.symbol for o in book.orders.values() if o.status == "OPEN"}
        symbols = sorted(waiting | set(book.positions))
        if symbols:
            after = book.session + timedelta(days=1)
            closes = self._provider.panel(symbols, start=after, end=newest)["close"]
            for day, row in zip(closes.index, closes.to_numpy(dtype=float), strict=True):
                prices = {
                    s: _money(p)
                    for s, p in zip(symbols, row, strict=True)
                    if math.isfinite(p) and p > 0
                }
                self._start_session(day.date(), prices)
        if book.session < newest:
            self._start_session(newest, {})

    # --- sessions and fills ---------------------------------------------------------------------

    def _start_session(self, day: date, prices: Mapping[str, Decimal]) -> None:
        book = self._book
        book.day_start_equity = self._equity()
        book.session = day
        for symbol, position in book.positions.items():
            position.bought_this_session = 0
            position.last_price = prices.get(symbol, position.last_price)
        # Before the orders are tried: a crash that breaks the limit must stop them filling.
        self._check_daily_loss()
        for order in list(book.orders.values()):
            if order.status == "OPEN" and order.symbol in prices:
                self._try_fill(order, prices[order.symbol])
        self._check_daily_loss()

    def _last_price(self, symbol: str) -> Decimal:
        session = self._book.session
        close = self._provider.panel([symbol], start=session, end=session)["close"].to_numpy()
        # A stock that didn't trade in this session has no price to fill against.
        if close.size and math.isfinite(close[-1, 0]) and close[-1, 0] > 0:
            return _money(close[-1, 0])
        raise ToolError(f"{symbol} has no price for {session}, so it can't be traded.")

    def _market_price(self, last: Decimal, side: Side) -> Decimal:
        if side == "BUY":
            return _to_tick(last * (1 + self._slippage), ROUND_CEILING)
        return max(_to_tick(last * (1 - self._slippage), ROUND_FLOOR), PAISE)

    def _fill_price(self, order: _Order, last: Decimal) -> Decimal | None:
        """The price this order fills at when the stock is at ``last``, or None to keep waiting."""
        buying = order.side == "BUY"
        if order.trigger_price is not None and not order.triggered:
            order.triggered = last >= order.trigger_price if buying else last <= order.trigger_price
            if not order.triggered:
                return None
        if order.price is None:
            return self._market_price(last, order.side)
        crossed = last <= order.price if buying else last >= order.price
        return last if crossed else None

    def _charges(self, side: Side, value: Decimal) -> Decimal:
        buy, sell = (float(value), 0.0) if side == "BUY" else (0.0, float(value))
        return _money(compute_costs(buy, sell, self._costs).total)

    def _try_fill(self, order: _Order, last: Decimal) -> None:
        price = self._fill_price(order, last)
        if price is None:
            return
        book = self._book
        value = price * order.quantity
        charges = self._charges(order.side, value)
        if order.side == "BUY":
            # A stop order can fill above the price its cash was set aside at.
            if value + charges > book.cash - self._reserved_cash(skip=order):
                self._cancel(order, "Not enough cash when the order was due to fill.")
                return
            position = book.positions.setdefault(order.symbol, _Position())
            position.quantity += order.quantity
            position.bought_this_session += order.quantity
            position.cost += value
            position.last_price = last
            book.cash -= value + charges
        else:
            position = book.positions[order.symbol]
            sold_cost = _money(position.cost * order.quantity / position.quantity)
            position.quantity -= order.quantity
            position.cost -= sold_cost
            position.last_price = last
            book.realised += value - sold_cost
            book.cash += value - charges
            if position.quantity == 0:
                del book.positions[order.symbol]
        book.charges += charges
        order.status, order.average_price, order.charges = "COMPLETE", price, charges
        self._record("order.filled", order)

    def _cancel(self, order: _Order, reason: str) -> None:
        order.status, order.reason = "CANCELLED", reason
        self._record("order.cancelled", order)

    # --- checks ---------------------------------------------------------------------------------

    def _check(self, order: _Order, last: Decimal) -> None:
        """Raise :class:`_Refused` if the account can't or mustn't take this order."""
        self._check_daily_loss()
        if self._kill.engaged:
            raise _Refused(f"Paper trading is stopped: {self._kill.reason}")
        if order.trigger_price is not None:
            passed = (
                last >= order.trigger_price if order.side == "BUY" else last <= order.trigger_price
            )
            if passed:
                word = "above" if order.side == "BUY" else "below"
                raise _Refused(f"The trigger price must be {word} the last price of {last}.")

        value = self._expected_price(order, last) * order.quantity
        limits = self._limits
        if value > Decimal(str(limits.max_order_value)):
            raise _Refused(
                f"The order is worth about {_inr(value)}, over the {_inr(limits.max_order_value)} "
                "limit for one order."
            )
        if order.side == "SELL":
            self._check_shares(order)
        else:
            self._check_buy(order, value)

    def _check_shares(self, order: _Order) -> None:
        position = self._book.positions.get(order.symbol)
        if position is None:
            raise _Refused(f"You don't hold any {order.symbol}.")
        free = self._sellable(order.symbol)
        if order.quantity > free:
            why = ""
            if position.bought_this_session:
                why = f" {position.bought_this_session} bought this session settle next session."
            raise _Refused(
                f"You can sell {free} of your {position.quantity} {order.symbol} shares now.{why}"
            )

    def _check_buy(self, order: _Order, value: Decimal) -> None:
        book, limits = self._book, self._limits
        needed = value + self._charges("BUY", value)
        free = book.cash - self._reserved_cash()
        if needed > free:
            raise _Refused(
                f"This needs {_inr(needed)} with charges, and {_inr(free)} is available."
            )
        waiting = [o for o in book.orders.values() if o.status == "OPEN" and o.side == "BUY"]
        names = set(book.positions) | {o.symbol for o in waiting}
        if order.symbol not in names and len(names) >= limits.max_open_positions:
            raise _Refused(f"You already have {len(names)} stocks, which is the limit.")
        held = book.positions.get(order.symbol)
        total = value + (held.value if held else ZERO)
        total += sum((self._reserve(o) for o in waiting if o.symbol == order.symbol), ZERO)
        share = total / self._equity() * 100
        if share > Decimal(str(limits.max_position_pct)):
            raise _Refused(
                f"{order.symbol} would be {share:.1f}% of the account, over the "
                f"{limits.max_position_pct:g}% limit for one stock."
            )

    def _expected_price(self, order: _Order, last: Decimal) -> Decimal:
        """The price used for limits and cash. For buys it is the most the order should pay."""
        if order.price is not None:
            return order.price
        return self._market_price(order.trigger_price or last, order.side)

    def _reserve(self, order: _Order) -> Decimal:
        value = self._expected_price(order, ZERO) * order.quantity
        return value + self._charges("BUY", value)

    def _reserved_cash(self, skip: _Order | None = None) -> Decimal:
        """Cash promised to waiting buys. They always have a price or a trigger."""
        return sum(
            (
                self._reserve(o)
                for o in self._book.orders.values()
                if o.status == "OPEN" and o.side == "BUY" and o is not skip
            ),
            ZERO,
        )

    def _sellable(self, symbol: str) -> int:
        """Settled shares not already promised to a waiting sell."""
        position = self._book.positions[symbol]
        promised = sum(
            o.quantity
            for o in self._book.orders.values()
            if o.status == "OPEN" and o.side == "SELL" and o.symbol == symbol
        )
        return position.quantity - position.bought_this_session - promised

    def _equity(self) -> Decimal:
        return self._book.cash + sum((p.value for p in self._book.positions.values()), ZERO)

    def _check_daily_loss(self) -> None:
        loss = self._book.day_start_equity - self._equity()
        limit = _money(self._limits.max_daily_loss)
        if loss >= limit and not self._kill.engaged:
            self._engage(
                f"The account lost {_inr(loss)} in the session of {self._book.session}, "
                f"at or over the {_inr(limit)} limit."
            )

    def _engage(self, reason: str) -> None:
        self._kill.engage(reason)
        for order in self._book.orders.values():
            if order.status == "OPEN":
                self._cancel(order, "Cancelled because paper trading was stopped.")

    # --- records --------------------------------------------------------------------------------

    def _remember(self, order: _Order) -> None:
        orders = self._book.orders
        orders[order.id] = order
        if order.client_order_id is not None:
            self._by_client_id[order.client_order_id] = order.id
        if len(orders) > KEEP_ORDERS:
            oldest = next((o for o in orders.values() if o.status != "OPEN"), None)
            if oldest is not None:
                del orders[oldest.id]
                if oldest.client_order_id is not None:
                    self._by_client_id.pop(oldest.client_order_id, None)

    def _record(self, event: str, order: _Order) -> None:
        self.audit.record(
            event,
            {
                "order_id": order.id,
                "symbol": order.symbol,
                "side": order.side,
                "quantity": order.quantity,
                "order_type": order.order_type,
                "price": _text(order.price),
                "trigger_price": _text(order.trigger_price),
                "average_price": _text(order.average_price),
                "charges": str(order.charges),
                "reason": order.reason,
            },
        )

    def to_state(self) -> dict[str, Any]:
        """Everything needed to rebuild the account, as plain JSON values.

        The audit log is not included. Give the account an ``AuditLog`` with a path to keep it.
        """
        book = self._book
        return {
            "version": STATE_VERSION,
            "synthetic": self._provider.synthetic,
            "starting_cash": str(self.starting_cash),
            "cash": str(book.cash),
            "session": book.session.isoformat(),
            "day_start_equity": str(book.day_start_equity),
            "realised": str(book.realised),
            "charges": str(book.charges),
            "costs": self._cost_name,
            "slippage_bps": str(self._slippage * 10_000),
            "limits": self._limits.model_dump(),
            "kill_switch": {"engaged": self._kill.engaged, "reason": self._kill.reason},
            "positions": {
                symbol: {
                    "quantity": p.quantity,
                    "cost": str(p.cost),
                    "last_price": str(p.last_price),
                    "bought_this_session": p.bought_this_session,
                }
                for symbol, p in book.positions.items()
            },
            "orders": [
                {
                    "id": o.id,
                    "symbol": o.symbol,
                    "side": o.side,
                    "quantity": o.quantity,
                    "order_type": o.order_type,
                    "price": _text(o.price),
                    "trigger_price": _text(o.trigger_price),
                    "client_order_id": o.client_order_id,
                    "placed_at": o.placed_at.isoformat(),
                    "status": o.status,
                    "triggered": o.triggered,
                    "average_price": _text(o.average_price),
                    "charges": str(o.charges),
                    "reason": o.reason,
                }
                for o in book.orders.values()
            ],
        }

    @classmethod
    def from_state(
        cls,
        state: Mapping[str, Any],
        provider: MarketDataProvider,
        *,
        audit: AuditLog | None = None,
    ) -> PaperAccount:
        """Rebuild an account saved with :meth:`to_state`."""
        if state.get("version") != STATE_VERSION:
            raise ValueError(f"can't read paper account state version {state.get('version')!r}")
        if state["synthetic"] != provider.synthetic:
            raise ValueError("the saved account used a different kind of price data")
        account = cls(
            provider,
            Decimal(state["starting_cash"]),
            RiskLimits.model_validate(state["limits"]),
            costs=state["costs"],
            slippage_bps=float(state["slippage_bps"]),
            audit=audit,
        )
        account.restore(state)
        return account

    def restore(self, state: Mapping[str, Any]) -> None:
        """Put this account's money, holdings, orders and kill switch back to a saved state."""
        book = _Book(
            cash=Decimal(state["cash"]),
            session=date.fromisoformat(state["session"]),
            day_start_equity=Decimal(state["day_start_equity"]),
            realised=Decimal(state["realised"]),
            charges=Decimal(state["charges"]),
        )
        by_client_id: dict[str, str] = {}
        for symbol, p in state["positions"].items():
            book.positions[symbol] = _Position(
                quantity=p["quantity"],
                cost=Decimal(p["cost"]),
                last_price=Decimal(p["last_price"]),
                bought_this_session=p["bought_this_session"],
            )
        for saved in state["orders"]:
            order = _Order(
                **{
                    **saved,
                    "price": _decimal(saved["price"]),
                    "trigger_price": _decimal(saved["trigger_price"]),
                    "average_price": _decimal(saved["average_price"]),
                    "charges": Decimal(saved["charges"]),
                    "placed_at": datetime.fromisoformat(saved["placed_at"]),
                }
            )
            book.orders[order.id] = order
            if order.client_order_id is not None:
                by_client_id[order.client_order_id] = order.id
        self._book, self._by_client_id = book, by_client_id
        self._kill.engaged = state["kill_switch"]["engaged"]
        self._kill.reason = state["kill_switch"]["reason"]


def _money(value: float | Decimal) -> Decimal:
    exact = value if isinstance(value, Decimal) else Decimal(repr(float(value)))
    return exact.quantize(PAISE, rounding=ROUND_HALF_UP)


def _to_tick(price: Decimal, rounding: str) -> Decimal:
    return ((price / TICK).to_integral_value(rounding=rounding) * TICK).quantize(PAISE)


def _float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _decimal(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


def _inr(value: float | Decimal) -> str:
    return f"₹{cast('float', value):,.2f}"


__all__ = [
    "AccountSnapshot",
    "OrderTicket",
    "OrderView",
    "PaperAccount",
    "PositionView",
    "RiskLimits",
]
