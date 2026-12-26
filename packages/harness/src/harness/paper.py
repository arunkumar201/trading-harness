"""A paper trading account for delivery (CNC) equity. Nothing here can reach a real broker.

How it behaves:

* Prices are daily closes, as traded. An order never fills at a price that was known when it was
  placed: it is tried at the close of each later session until it fills or is cancelled. Placed
  from 15:00 IST on, that session's close doesn't count.
* A split or bonus changes the shares held, pays cash for any part of a share, and cancels the
  stock's waiting orders. It must be loaded by the time its ``ex_date`` is processed.
* Market orders pay slippage, rounded to the next tick against you. Limits never fill worse than
  the limit. An order fills in full or not at all. A stock that closed at its circuit limit doesn't
  fill on the side that would have had nobody to trade with.
* Shares bought in a session can't be sold on that day. With exchange rules an order from the next
  day on can sell them, also before that day's close (T+1). Shares and cash promised to waiting
  orders can't be used twice.
* With :class:`~harness.exchange.ExchangeRules`, tick, lot, price band and charges are those of the
  day, an order on a day without a session is refused, and an order ends with the session it was
  placed for. A split or bonus then counts from the morning of its ``ex_date``.
* Every order passes the checks in :mod:`harness.risk`, and a waiting buy passes the size, cash
  and exposure ones again before it fills. No order fills in a stock that is switched off.
* Every fill is a balanced entry in :mod:`harness.ledger`. :meth:`PaperAccount.reconcile` works the
  books out again from those entries and compares.

Currencies:

* A share is paid in the currency of its market, from the cash the account has in that currency.
  Nothing here turns one into another. Each has a purse of its own, and a ledger entry is in one.
* The risk limits are in rupees and count the whole account. For that alone the account needs a
  rate, which ``rates`` gives. Without a rate, an order in another currency is refused.
* An account that never had anything but rupees is saved as it was before there were purses.

Markets outside India:

* ``abroad`` gives the account a market with days, prices and rules of its own. The days are those
  of the market's own time zone. An order there waits for a close there, and India's days, closes
  and holidays do nothing to it.
* The day of the account, which the daily loss limit goes by, stays the Indian one. A close abroad
  moves what the account is worth in that day, and can stop it.
* Shares there can be sold on the day they were bought, where the market's rules say so.
* When such a market is closed to the account again, waiting orders there are cancelled at its next
  use. Shares stay in it at their last price, can't be traded, and hold up nothing else.

Trading states:

* ``ACTIVE`` takes orders.
* ``REDUCING`` takes only sells, which always shrink a position here, and cancels.
* ``HALTED`` takes cancels and questions. The kill switch, a loss limit or books that don't match
  lead here, and waiting orders are cancelled. Only a named person can leave it.

While a session is open, :meth:`PaperAccount.match` can fill waiting orders at single trades too.
:meth:`PaperAccount.offer` says that one is. Those fills pass the same checks as one at a close, and
an order that no trade fills is still tried at the close. A trade never fills an order that is
newer than it, and shares bought on the day of a session can't be sold in it.

Orders can also be filled by an :class:`~harness.execution.ExecutionAdapter` during the day. After
:meth:`PaperAccount.use_trades` an accepted order is SUBMITTED, daily closes fill nothing, and the
caller sends the order to the adapter and books what comes back with :meth:`PaperAccount.book`.

A saved account always starts ``HALTED`` and goes back to its earlier state only if the books agree.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, Field

from harness.abroad import KnownRate, MarketAbroad, Rates, is_fresh
from harness.calendar import CLOSE_PRICE_FROM, CLOSE_PRICE_WINDOW, IST, SessionCalendar, close_for
from harness.charges import BROKERAGE, NoRates, broker_charges, charges_on
from harness.domain import (
    RUPEES,
    ChargeableTrade,
    CurrencyMismatch,
    InstrumentId,
    Money,
    Price,
    Quantity,
    company_of,
    us_market_open,
)
from harness.events import DomainEvent, EventType, stable_id
from harness.exchange import ExchangeRules, with_rule
from harness.execution import (
    ExecutionEvent,
    OrderExpired,
    OrderFilled,
    OrderTriggered,
    VenueOrder,
)
from harness.execution.rules import BlockReason, band_block, band_limits, market_price
from harness.intraday import OpenSession, Trade
from harness.ledger import POSITION, Balances, Entry, Fill, Ledger, Postings, fill_id
from harness.limit_use import RiskView, limit_uses
from harness.market import MarketDataProvider, NoPrices, ShareAction, listings
from harness.markets import CURRENCIES, US_MARKETS, currency_of, market_abroad
from harness.money import PAISE, ZERO, Rupees, exact, money
from harness.orders import (
    TRANSITIONS,
    WORKING,
    FillsIn,
    IllegalTransition,
    Order,
    OrderState,
    OrderTicket,
    OrderView,
    Side,
)
from harness.risk import (
    FILL_CHECKS,
    CompanyTotals,
    Denial,
    InstrumentRule,
    ReasonCode,
    RiskContext,
    RiskLimits,
    TradingState,
    decide,
    loss_denial,
)
from harness.risk.state import Actor, ActorKind, change_state, freer, require_allowed
from harness.tools import ToolError

KEEP_ORDERS = 1000
SHOW_ORDERS = 100
_NO_SESSION = date(1990, 1, 1)
"""The session of an account made while no price is stored. It is in no event and no record of
performance: the first stored price replaces it."""
STATE_VERSION = 2
CURRENCIES_VERSION = 4
"""Of an account that has, or once had, more than rupees. An older app refuses it."""
MARKETS_VERSION = 6
"""Of an account that has been in a market outside India. An app that has one day for the whole
account refuses it.

3, 5 and 7 are the same three in the API's document, without finished orders:
harness_api.core.document.
"""
SYSTEM = Actor(ActorKind.SYSTEM, "system")

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


class FinishedOrders:
    """Remembers how finished orders are saved, so that each load and save of an account doesn't
    rebuild up to ``KEEP_ORDERS`` of them that can't change any more.

    Give the same one to every ``from_state`` of one account, one at a time. It answers only for
    the very dict and the very order that belong together, so an account read from elsewhere is
    built in full. What it gives back equals what it saves the work of making.
    """

    def __init__(self) -> None:
        self._known: dict[str, tuple[dict[str, Any], Order]] = {}

    def order(self, saved: dict[str, Any]) -> Order:
        known = self._known.get(saved["id"])
        return known[1] if known is not None and known[0] is saved else Order.from_state(saved)

    def states(self, orders: Iterable[Order]) -> list[Any]:
        states: list[Any] = []
        finished: dict[str, tuple[dict[str, Any], Order]] = {}
        for order in orders:
            known = self._known.get(order.id)
            if known is None or known[1] is not order:
                known = (order.to_state(), order)
                if TRANSITIONS[order.state]:  # it may still change
                    states.append(known[0])
                    continue
            finished[order.id] = known
            states.append(known[0])
        self._known = finished
        return states


class PositionView(BaseModel):
    """Every amount is in ``currency``."""

    symbol: str
    currency: str = RUPEES
    quantity: int
    average_price: Rupees
    last_price: Rupees
    market_value: Rupees
    unrealised_pnl: Rupees
    sellable_quantity: int
    priced_on: date | None = Field(
        default=None,
        description="The session of last_price, for a share outside India. Null for an Indian one, "
        "whose price is that of the account's own session.",
    )


class KillSwitchView(BaseModel):
    engaged: bool
    reason: str | None


class DayResult(NamedTuple):
    session: date
    loss: Decimal
    """Equity at the start of the session less equity now. Negative on a day in profit."""
    limit: Decimal


class AccountUse(NamedTuple):
    """What an account adds to the total of its company."""

    day: date
    at_stake: Decimal
    """Holdings and waiting buys in rupees."""
    loss: Decimal
    """In the session of ``day``. Below 0 on a day in profit."""


@dataclass(frozen=True, slots=True)
class CompanyRules:
    """What a company with several accounts has set for each of them."""

    limits: RiskLimits
    limits_by: str
    limits_reason: str
    state: TradingState
    state_reason: str
    state_by: Actor
    totals: CompanyTotals | None
    """None: there is no total to check."""
    missed_stop: bool = False
    """The company stopped since this account last changed, also when it trades again now."""

    @property
    def on_entry(self) -> tuple[TradingState, str]:
        """The state that the account can't be freer than when a change of it begins, and why. A
        trader may go from a stop to sells only, but not for an account that hasn't stopped yet."""
        if self.missed_stop and self.state == "REDUCING":
            return "HALTED", "Paper trading was stopped for the whole company."
        return self.state, self.state_reason


class BalanceView(BaseModel):
    """What an account has in one currency, with every amount in it.

    ``realised_pnl`` and ``unrealised_pnl`` are before charges.
    """

    currency: str
    cash: Rupees
    equity: Rupees
    starting_cash: Rupees
    realised_pnl: Rupees
    unrealised_pnl: Rupees
    charges_paid: Rupees


class RateView(BaseModel):
    """The rate behind a total: rupees for one unit of ``currency``."""

    currency: str
    rate: Rupees
    as_of: datetime | None = Field(description="The moment the rate is from, if that is known.")
    source: str | None
    synthetic: bool | None = Field(description="True when the rate is made up.")


class TotalView(BaseModel):
    """The whole account in one currency. ``cash`` and ``holdings`` add up to ``equity``, which is
    what the risk limits go by."""

    currency: str = RUPEES
    equity: Rupees
    cash: Rupees
    holdings: Rupees
    rates: list[RateView]


class AccountSnapshot(BaseModel):
    """The whole account. ``realised_pnl`` and ``unrealised_pnl`` are before charges.

    The amounts of the account itself are what it has in rupees, the first of ``balances``. Only
    ``total`` adds several currencies up.
    """

    cash: Rupees
    equity: Rupees
    starting_cash: Rupees
    realised_pnl: Rupees
    unrealised_pnl: Rupees
    charges_paid: Rupees
    balances: list[BalanceView] = Field(
        default=[], description="One for each currency. Empty from a server before there were any."
    )
    total: TotalView | None = Field(
        default=None,
        description="Everything together, with the rates it was worked out by. Null for an account "
        "with rupees only, whose amounts are the total.",
    )
    positions: list[PositionView]
    orders: list[OrderView]
    limits: RiskLimits
    trading_state: TradingState
    trading_state_reason: str | None
    kill_switch: KillSwitchView
    synthetic: bool
    as_of: date
    fills_in: FillsIn = "CLOSE"
    """Where an order placed now is tried first."""
    reset_at: datetime | None = None
    """When the account last started again. ``orders`` holds only those from then on."""


class OrderPreview(BaseModel):
    """What would happen to an order placed now. Nothing was changed to find out."""

    ticket: OrderTicket
    currency: str = RUPEES
    """Of the estimates."""
    allowed: bool
    reason_code: str | None
    reason: str | None
    estimated_price: Rupees
    estimated_value: Rupees
    estimated_charges: Rupees
    limits_version: int


class Difference(BaseModel):
    """One place where the stored account and its ledger disagree."""

    field: str
    expected: str
    actual: str

    def __str__(self) -> str:
        return f"{self.field} should be {self.expected}, but is {self.actual}"


class OrderRefused(ToolError):
    """The checks refused an order. ``code`` is one of :class:`harness.risk.ReasonCode`."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code


@dataclass(frozen=True, slots=True)
class OrderChange:
    """What became of a change. With ``refused``, the order is what it was before."""

    order: OrderView
    refused: Denial | None = None


class OrderIdReused(ToolError):
    """A ``client_order_id`` came again with another order. Nothing was placed."""

    def __init__(self) -> None:
        super().__init__(
            "That client_order_id was already used for another order. Nothing was placed."
        )


@dataclass(slots=True)
class _Position:
    cost: Money
    """In the currency of the stock, which is the one of ``last_price`` too."""
    quantity: int = 0
    last_price: Decimal = ZERO
    bought_this_session: int = 0
    sector: str = ""

    @property
    def currency(self) -> str:
        return self.cost.currency

    @property
    def value(self) -> Money:
        return Money(self.last_price * self.quantity, self.currency)


_ONE = KnownRate(Decimal(1))


@dataclass(slots=True)
class _Purse:
    """What the account has in one currency. The amounts name it, so none in another can get in."""

    starting: Money
    cash: Money
    realised: Money
    charges: Money
    rate: KnownRate
    """Rupees for one unit, the newest that was known."""

    @classmethod
    def of(cls, starting: Money, rate: KnownRate = _ONE) -> _Purse:
        nothing = Money(0, starting.currency)
        return cls(starting, starting, nothing, nothing, rate)


@dataclass(frozen=True, slots=True)
class _Ex:
    symbol: str
    ex_date: date
    ratio: Fraction


@dataclass(slots=True)
class _Book:
    purses: dict[str, _Purse]
    """By currency, rupees first. One that was opened is never taken away."""
    session: date
    day_start_equity: Decimal
    """In rupees with everything counted, as ``peak_equity`` is."""
    peak_equity: Decimal
    positions: dict[str, _Position] = field(default_factory=dict)
    orders: dict[str, Order] = field(default_factory=dict)
    auto_fills: dict[str, int] = field(default_factory=dict)
    went_ex: list[_Ex] = field(default_factory=list)
    """Splits already made whose ``ex_date`` is after ``session``: its closes are older."""
    opened: date | None = None
    """The day after ``session`` whose trades have filled an order, before its close is known.
    ``day_start_equity`` is then that day's."""
    abroad: dict[str, date] = field(default_factory=dict)
    """The newest session of each market outside India, by its code. ``session`` is India's."""

    @property
    def cash(self) -> Money:
        """In rupees, as are ``realised`` and ``charges``."""
        return self.purses[RUPEES].cash

    @property
    def realised(self) -> Money:
        return self.purses[RUPEES].realised

    @property
    def charges(self) -> Money:
        return self.purses[RUPEES].charges


class _Closes(NamedTuple):
    """A session that is over, with the closes that count for the account."""

    day: date
    code: str
    """Of a market outside India. Empty for India, which is the first to close on any day."""
    prices: dict[str, Decimal]
    actions: list[ShareAction]


def _order_id(account_id: str, number: int) -> str:
    """Unique over all accounts. The accounts of the first organisation keep their short ids."""
    made = stable_id(account_id, "order", number)
    return f"paper-{made.replace('-', '') if account_id.startswith('org-') else made[-12:]}"


class PaperAccount:
    """One simulated account that takes its prices from ``provider``.

    Methods never await, so calls from one event loop can't interleave. Don't share an account
    between threads without a lock.

    ``account_id`` seeds every order and event id, so it must be unique among accounts whose events
    are stored together. ``rules`` gives what the exchange has set for each day, and is not saved.
    ``clock`` returns the current time with a zone. ``session`` is the one the account starts in, by
    default the provider's newest. ``other_cash`` is what it starts with beside rupees, by currency,
    and needs ``rates``.

    ``abroad`` is the markets outside India that are open to the account, by code. Without it, as in
    a replay, ``provider`` and its days stand for every market.
    """

    def __init__(
        self,
        provider: MarketDataProvider,
        starting_cash: float | Decimal = 1_000_000,
        limits: RiskLimits | None = None,
        *,
        costs: str = "zerodha",
        slippage_bps: float = 5.0,
        account_id: str = "paper",
        clock: Clock = utc_now,
        calendar: SessionCalendar | None = None,
        session: date | None = None,
        rules: ExchangeRules | None = None,
        finished: FinishedOrders | None = None,
        other_cash: Mapping[str, Decimal] | None = None,
        rates: Rates | None = None,
        abroad: Mapping[str, MarketAbroad] | None = None,
    ) -> None:
        if not math.isfinite(starting_cash) or money(starting_cash) <= 0:
            raise ValueError("starting_cash must be above 0")
        if not 0 <= slippage_bps < 10_000:
            raise ValueError("slippage_bps must be between 0 and 10000")
        self._provider = provider
        self._synthetic = provider.synthetic
        self._limits = limits or RiskLimits()
        if costs != "zero" and costs not in BROKERAGE:
            raise ValueError(f"costs must be zero or one of {', '.join(BROKERAGE)}, not {costs!r}")
        self._cost_name = costs
        self._slippage_bps = exact(slippage_bps)
        self._clock = clock
        # Counting every weekday can only make prices look older than they are, never newer.
        self._calendar = calendar or SessionCalendar(assume_weekdays=True)
        self.account_id = account_id
        self._state: TradingState = "ACTIVE"
        self._state_reason: str | None = None
        self._reset_at: datetime | None = None
        self._changes: list[datetime] = []  # accepted order changes of the last second
        self._rates = rates
        self._abroad = abroad
        self._days_abroad: dict[str, tuple[date, str | None]] = {}
        """``_day`` and ``_shut`` of each market outside India."""
        cash = Money(money(starting_cash))
        self._book = _Book(
            purses={RUPEES: _Purse.of(cash)},
            session=session or _newest_session(provider),
            day_start_equity=cash,
            peak_equity=cash,
        )
        self._ledger = Ledger.start(cash, other_cash)
        if other_cash:
            self._book.purses |= self._purses(other_cash)
            self._book.day_start_equity = self._book.peak_equity = self._equity()
        self._rules = rules
        self._finished = finished or FinishedOrders()
        self._day = self._book.session
        """The day whose rules count: the one an order is placed for, or the one it fills on."""
        self._shut: str | None = None
        """Why an order can't be placed today."""
        self._by_client_id: dict[str, str] = {}
        # shortcut: only grows, move it to the database's unique key once orders are stored there
        self._old_client_ids: dict[str, None] = {}
        """Keys of orders that are no longer kept, oldest first."""
        self._orders_made = 0
        self._events_made = 0
        self._events: list[DomainEvent] = []
        self._sectors: tuple[date, dict[str, str]] | None = None
        self._fills_from: Literal["closes", "trades"] = "closes"
        self._traded: Mapping[str, Decimal] = {}
        self._traded_on: date | None = None
        self._open: OpenSession | None = None
        self._company: CompanyTotals | None = None
        self.blocked: Counter[BlockReason] = Counter()
        """Closes at which a circuit limit alone kept a waiting order from filling. Not saved."""

    # --- orders ---------------------------------------------------------------------------------

    @property
    def provider(self) -> MarketDataProvider:
        return self._provider

    @property
    def starting_cash(self) -> Decimal:
        """In rupees."""
        return self._book.purses[RUPEES].starting

    @property
    def limits(self) -> RiskLimits:
        return self._limits

    @property
    def costs(self) -> str:
        """The broker whose charges apply."""
        return self._cost_name

    @property
    def currencies_abroad(self) -> tuple[str, ...]:
        """Those of the markets outside India that are open to the account."""
        found = (US_MARKETS[code].currency for code in self._abroad or {})
        return tuple(dict.fromkeys(found))

    @property
    def trading_state(self) -> TradingState:
        return self._state

    @property
    def ledger(self) -> tuple[Entry, ...]:
        """The newest ledger entries. Older ones are in the opening balances and in past events."""
        return self._ledger.entries

    def place_order(self, ticket: OrderTicket, *, strategy_id: str | None = None) -> OrderView:
        """Place an order. It waits for a later price, or comes back REJECTED with the reason.

        ``strategy_id`` marks an order that no person asked for one by one.
        """
        self.refresh()
        if ticket.client_order_id in self._old_client_ids:
            raise ToolError(
                "That client_order_id was already used for an older order. Nothing was placed."
            )
        if ticket.client_order_id in self._by_client_id:
            first = self._book.orders[self._by_client_id[ticket.client_order_id]]
            if not first.is_for(ticket):
                raise OrderIdReused
            return self._view(first)
        now, symbol = self._now(), self._ordered(ticket)
        if self._code(symbol) and self._fills_from == "trades":
            raise ToolError("Only Indian shares can be traded this way. Nothing was placed.")
        self._go_ex(symbol)
        self._use_day_of(now)
        last = self._quote(symbol)
        self._mark()
        order = self._build(ticket, last, strategy_id, now)
        context = self._context(order, last, now)
        denial = decide(context)
        self._orders_made += 1
        order.id = _order_id(self.account_id, self._orders_made)
        if denial is not None:
            if denial.code in (ReasonCode.DAILY_LOSS, ReasonCode.DRAWDOWN):
                self._halt(denial.reason, _rule(denial))
            order.move(OrderState.DENIED)
            order.reason, order.reason_code = denial.reason, denial.code.value
            self._emit("OrderDenied", {"order": order.to_state(), "denial": denial.to_state()})
        elif self._fills_from == "trades":
            order.move(OrderState.SUBMITTED)
            self._emit("OrderSubmitted", {"order": order.to_state()})
        else:
            order.move(OrderState.ACCEPTED)
            if self._rules is not None:
                order.fills_in, order.fills_on = self._tried_in(order)
            self._emit("OrderAccepted", {"order": order.to_state()})
        self._remember(order)
        return self._view(order)

    def preview(self, ticket: OrderTicket, *, strategy_id: str | None = None) -> OrderPreview:
        """Run every check on an order and estimate its cost, without changing anything."""
        account, symbol = self, self._ordered(ticket)
        behind = self._provider.last_session() > self._book.session or self._due(symbol)
        left = any(self._is_closed(o.symbol) for o in self._working())  # refresh cancels those
        if behind or left or self._behind_abroad():
            account = type(self).from_state(
                self.to_state(),
                self._provider,
                clock=self._clock,
                calendar=self._calendar,
                rules=self._rules,
                rates=self._rates,
                abroad=self._abroad,
            )
            account._traded, account._traded_on = self._traded, self._traded_on
            account._open, account._company = self._open, self._company
            account.refresh()
            account._go_ex(symbol)
        now = account._now()
        account._use_day_of(now)
        last = account._quote(symbol)
        order = account._build(ticket, last, strategy_id, now)
        context = account._context(order, last, now)
        denial = decide(context)
        return OrderPreview(
            ticket=ticket,
            currency=context.currency,
            allowed=denial is None,
            reason_code=denial.code.value if denial else None,
            reason=denial.reason if denial else None,
            estimated_price=account._expected_price(order),
            estimated_value=context.value,
            estimated_charges=context.charges,
            limits_version=account._limits.version,
        )

    def cancel_order(self, order_id: str) -> OrderView:
        """Cancel a waiting order, in any trading state. A finished or unproven one is refused."""
        # A price source that is down must never stop a cancel.
        self._refresh_if_possible()
        order = self._waiting(order_id, "cancelled")
        self._cancel(order, ReasonCode.CANCELED_BY_USER, "Cancelled by you.")
        return self._view(order)

    def _waiting(self, order_id: str, to_be: str) -> Order:
        order = self._book.orders.get(order_id)
        if order is None:
            raise ToolError(f"There is no paper order with the id {order_id}.")
        if not order.working:
            if TRANSITIONS[order.state]:  # not finished: SUBMITTED or UNKNOWN
                raise ToolError(
                    f"That order's outcome isn't confirmed yet, so it can't be {to_be}."
                )
            raise ToolError(f"That order is already {order.view().status.lower()}.")
        return order

    def modify_order(
        self,
        order_id: str,
        *,
        quantity: int | None = None,
        price: Decimal | None = None,
        trigger_price: Decimal | None = None,
    ) -> OrderChange:
        """Change a waiting order in one step. What is left out stays as it is.

        It passes every check that a new order does, and is then as if it was placed now: no price
        that was known before fills it. When a check refuses, the order waits on unchanged. Raises
        pydantic's ``ValidationError`` for a change that no order of its type can have.
        """
        self.refresh()
        order = self._waiting(order_id, "changed")
        if self._fills_from == "trades" or order.state is OrderState.CANCEL_PENDING:
            raise ToolError("That order can't be changed now. Cancel it and place a new one.")
        kind = order.order_type
        if order.triggered:
            if trigger_price is not None and exact(trigger_price) != order.trigger_price:
                raise ToolError("That order has already been triggered, so only its price counts.")
            kind = "LIMIT" if kind == "SL" else "MARKET"
            trigger_price = None
        elif trigger_price is None:
            trigger_price = order.trigger_price
        ticket = OrderTicket(
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity if quantity is None else quantity,
            order_type=kind,
            price=order.price if price is None else price,
            trigger_price=trigger_price,
        )
        if ticket.quantity <= order.filled_quantity:
            raise ToolError(f"{order.filled_quantity} shares of that order are already filled.")
        changed = replace(
            order,
            quantity=ticket.quantity,
            price=None if ticket.price is None else exact(ticket.price),
            trigger_price=order.trigger_price
            if ticket.trigger_price is None
            else exact(ticket.trigger_price),
        )
        if changed == order:
            return OrderChange(self._view(order))
        now, book = self._now(), self._book
        self._use_day_of(now)
        last = self._quote(order.symbol)
        self._mark()
        changed.last_price = last or order.last_price
        changed.limits_version = self._limits.version
        book.orders[order.id] = changed  # in its place, so that it isn't counted twice
        try:
            denial = decide(self._context(changed, last, now))
        finally:
            book.orders[order.id] = order
        if denial is not None:
            if denial.code in (ReasonCode.DAILY_LOSS, ReasonCode.DRAWDOWN):
                self._halt(denial.reason, _rule(denial))
            return OrderChange(self._view(order), denial)
        changed.changed_at = now
        self._changes = [at for at in self._changes if at > now - timedelta(seconds=1)] + [now]
        if self._rules is not None:
            changed.fills_in, changed.fills_on = self._tried_in(changed)
        book.orders[order.id] = changed
        was = order.to_state()
        before = {name: was[name] for name in ("quantity", "price", "trigger_price")}
        self._emit("OrderModified", {"order": changed.to_state(), "before": before})
        return OrderChange(self._view(changed))

    # --- orders filled during the day -----------------------------------------------------------

    def offer(self, session: OpenSession | None) -> None:
        """Say whether trades can fill orders now. It isn't saved with the account."""
        if session is not None and session.practice and not self._synthetic:
            raise ValueError("a practice session is for sample prices only")
        self._open = session

    def match(self, trades: Mapping[str, Trade]) -> None:
        """Let the newest trades of the offered session fill the waiting orders.

        Changes nothing when none of them can fill now.
        """
        if self._open is None or self._fills_from == "trades":
            return
        self.refresh()
        day = self._open_day(self._open)
        due = [o for o in self._working() if self._reached(o, trades.get(o.symbol), day)]
        if not due:
            return
        if day > self._book.session and self._book.opened != day:
            self._book.opened, self._book.day_start_equity = day, self._equity()
            self._mark_rates()
        self._day, self._shut = day, None
        for symbol, position in self._book.positions.items():
            if symbol in trades:
                position.last_price = money(trades[symbol].price)
        # As at a close: a fall that breaks a limit must stop them filling.
        self._stop_on_loss()
        for order in due:
            # Again, because the one before it may have sold the shares or stopped the trading.
            if order.working and self._reached(order, trade := trades[order.symbol], day):
                order.fills_in, order.fills_on = self._kind(self._open), day
                self._try_fill(order, money(trade.price), order.last_price)
        self._stop_on_loss()

    def _open_day(self, session: OpenSession) -> date:
        return max(session.day, self._book.session)

    @staticmethod
    def _kind(session: OpenSession) -> FillsIn:
        return "PRACTICE" if session.practice else "DAY"

    def _tried_in(self, order: Order) -> tuple[FillsIn, date]:
        """The session a new order is tried in first."""
        if code := self._code(order.symbol):
            return "CLOSE", self._days_abroad[code][0]
        if self._open is not None:
            day = self._open_day(self._open)
            if self._has_settled(order, day):
                return self._kind(self._open), day
        return "CLOSE", self._day

    def _has_settled(self, order: Order, day: date) -> bool:
        if order.side == "BUY":
            return True
        held = self._book.positions.get(order.symbol)
        return held is not None and order.remaining <= held.quantity - self._unsettled(
            order.symbol, day
        )

    def _reached(self, order: Order, trade: Trade | None, day: date) -> bool:
        """Whether ``trade`` came after the order, at a price that fills or triggers it."""
        if trade is None or trade.at <= order.asked_at or not self._has_settled(order, day):
            return False
        price, buying = money(trade.price), order.side == "BUY"
        trigger = None if order.triggered else order.trigger_price
        if trigger is not None:
            return price >= trigger if buying else price <= trigger
        if order.price is not None and (price > order.price if buying else price < order.price):
            return False
        return self._band_block(order, price, order.last_price) is None

    # --- orders filled by an execution adapter ----------------------------------------------------

    def use_trades(self, prices: Mapping[str, Decimal], on: date | None) -> None:
        """Take prices from trades, not closes, and leave the fills to an execution adapter.

        ``prices`` is the last trade of each symbol whose price is still fresh, and ``on`` the
        session of the newest one. The choice is saved with the account, the prices are not.
        """
        self._fills_from, self._traded_on = "trades", on
        self._traded = {symbol: money(price) for symbol, price in prices.items()}

    def use_closes(self) -> None:
        """Go back to filling at daily closes, as a new account does."""
        self._fills_from, self._traded, self._traded_on = "closes", {}, None

    @property
    def unproven(self) -> list[Order]:
        """Orders that were sent, or about to be, and have no answer saved."""
        states = (OrderState.SUBMITTED, OrderState.UNKNOWN)
        return [o for o in self._book.orders.values() if o.state in states]

    def accept_order(self, order_id: str) -> None:
        """The adapter took a SUBMITTED order. Changes nothing for one that has moved on."""
        order = self._book.orders[order_id]
        if order.state is OrderState.SUBMITTED:
            order.move(OrderState.ACCEPTED)
            self._emit("OrderAccepted", {"order": order.to_state()})
            if self._state == "HALTED" or (self._state == "REDUCING" and order.side == "BUY"):
                self._cancel_untaken([order])  # trading was stopped while it was on its way

    def book(self, report: ExecutionEvent) -> None:
        """Record what an adapter did to an order. The same report again changes nothing.

        A fill has happened, so no limit can refuse it. One that doesn't fit the books stops
        trading.
        """
        self.refresh()
        self._day = self._book.session
        self._mark()
        order = self._book.orders.get(report.order_id)
        if isinstance(report, OrderFilled):
            if self._ledger.has_fill(report.fill_id):
                return
            if order is None or not order.working:
                self._halt(f"Fill {report.fill_id} is for an order that isn't waiting.", SYSTEM)
                return
            if report.fill_id != fill_id(order.id, order.filled_quantity):
                self._halt(f"Fill {report.fill_id} came out of order.", SYSTEM)
                return
            quantity, price = int(report.quantity), money(report.price)
            charges = self._cost(order, quantity, price)
            last = self._traded.get(order.symbol, price)
            self._book_fill(order, quantity, price, charges, last)
            self._stop_on_loss()
        elif order is None or not order.working:
            return
        elif isinstance(report, OrderExpired):
            order.move(OrderState.EXPIRED)
            self._emit("OrderExpired", {"order": order.to_state()})
        elif isinstance(report, OrderTriggered) and not order.triggered:
            order.triggered = True
            self._emit("OrderTriggered", {"order": order.to_state()})

    def settle(self, order_id: str, record: VenueOrder | None) -> None:
        """Give an unproven order the outcome in ``record``, which is the adapter's own.

        None means that the adapter never got the order. It is not sent again.
        """
        order = self._book.orders[order_id]
        if order.state is OrderState.SUBMITTED:
            order.move(OrderState.UNKNOWN)
            why = "The app stopped before the answer was saved."
            self._emit("OrderUnknown", {"order": order.to_state(), "reason": why})
        if order.state is not OrderState.UNKNOWN:
            return
        if record is None or record.state is OrderState.REJECTED:
            order.move(OrderState.REJECTED)
            order.reason = "It never reached the market. Place it again if you still want it."
            order.reason_code = ReasonCode.NOT_SENT.value
            self._emit("OrderRejected", {"order": order.to_state(), "reconciled": True})
            return
        filled = order.filled_quantity > 0
        order.move(OrderState.PARTIALLY_FILLED if filled else OrderState.ACCEPTED)
        self._emit("OrderAccepted", {"order": order.to_state(), "reconciled": True})
        for fill in record.fills:
            self.book(fill)
        if order.working and record.state is OrderState.CANCELED:
            self._cancel(order, ReasonCode.CANCELED_BY_USER, "Cancelled before the app stopped.")
        elif order.working and record.state is OrderState.EXPIRED:
            self.book(OrderExpired(order_id=order.id, at=self._now()))

    def _mark(self) -> None:
        for symbol, position in self._book.positions.items():
            position.last_price = self._traded.get(symbol, position.last_price)

    # --- controls: for a logged-in person, never for a tool ---------------------------------------

    def set_kill_switch(
        self, engaged: bool, reason: str | None = None, *, actor: Actor | None = None
    ) -> AccountSnapshot:
        """Stop all paper trading, or allow it again. Releasing needs an actor and a reason."""
        actor = actor or Actor(ActorKind.PERSON, "user" if engaged else "")
        if engaged:
            return self.set_trading_state("HALTED", actor=actor, reason=reason or "Stopped by you.")
        return self.set_trading_state("ACTIVE", actor=actor, reason=reason)

    def set_trading_state(
        self, state: TradingState, *, actor: Actor, reason: str | None
    ) -> AccountSnapshot:
        """Change the trading state, if ``actor`` may: :mod:`harness.risk.state` says who can.

        Going to ACTIVE is refused while the books don't match or the session's loss is over its
        limit. If the fall from the peak is over its limit, going to ACTIVE accepts today's equity
        as the new peak.
        """
        _, why = _signed(actor.id, reason)
        require_allowed(self._state, state, actor)
        if state == "HALTED":
            # No prices are read here, so the switch works when the price source is down.
            self._halt(why, actor)
            return self._snapshot()
        before = self._state
        self.refresh()
        if self._state != before:
            raise ToolError(f"Trading has just been stopped: {self._state_reason}")
        if self._state == state:
            return self._snapshot()
        differences = self.reconcile()
        if differences:
            raise ToolError(f"The books don't match, so trading stays stopped: {differences[0]}.")
        if state == "ACTIVE":
            breach = self._loss_breach()
            if breach is not None and breach.code is ReasonCode.DAILY_LOSS:
                raise ToolError(
                    f"{breach.reason} It can go to REDUCING now, or to ACTIVE next session."
                )
            if breach is not None:
                self._book.peak_equity = self._equity()
        self._move_state(state, why, actor)
        return self._snapshot()

    def set_limits(
        self, limits: RiskLimits, *, operator: str | None, reason: str | None
    ) -> RiskLimits:
        """Use new limits from now on. They get the next version number, whatever they carry."""
        who, why = _signed(operator, reason)
        before = self._limits
        # Validated again: ``model_copy`` can build limits that were never checked.
        self._limits = RiskLimits.model_validate(
            {**limits.model_dump(), "version": before.version + 1}
        )
        self._emit(
            "LimitsChanged",
            {
                "from": before.to_state(),
                "to": self._limits.to_state(),
                "operator": who,
                "reason": why,
            },
        )
        return self._limits

    def follow(self, company: CompanyRules) -> None:
        """Take over the company's limits, and stop where the company has. Reads no prices, and
        never allows more trading than there was."""
        if self._limits != company.limits:
            before, self._limits = self._limits, company.limits
            self._emit(
                "LimitsChanged",
                {
                    "from": before.to_state(),
                    "to": self._limits.to_state(),
                    "operator": company.limits_by,
                    "reason": company.limits_reason,
                },
            )
        state, reason = company.on_entry
        if freer(self._state, state):
            self._move_state(state, reason, company.state_by)
        elif company.missed_stop:
            self._cancel_all(
                self._working(),
                ReasonCode.TRADING_HALTED,
                "Cancelled because paper trading was stopped.",
            )
        self._company = company.totals

    def resume_strategy(
        self, strategy_id: str, *, operator: str | None, reason: str | None
    ) -> None:
        """Let a strategy trade again after it used up its automatic fills."""
        who, why = _signed(operator, reason)
        fills = self._book.auto_fills.pop(strategy_id, None)
        if fills is None:
            raise ToolError(f"Strategy {strategy_id} has had no automatic fills.")
        self._emit(
            "StrategyResumed",
            {"strategy_id": strategy_id, "fills": fills, "operator": who, "reason": why},
        )

    def reset(
        self,
        starting_cash: Decimal,
        *,
        operator: str | None,
        reason: str | None,
        other_cash: Mapping[str, Decimal] | None = None,
    ) -> AccountSnapshot:
        """Start again with ``starting_cash``, ``other_cash`` in other currencies, and no shares.

        Nothing is deleted: waiting orders are cancelled, and new ledger entries take the shares,
        profits and charges out, one entry for each currency. Limits stay, and so do today's loss
        and the trading state: a stopped account stays stopped until a person starts it. Books that
        don't match are refused.
        """
        who, why = _signed(operator, reason)
        if not starting_cash.is_finite() or starting_cash <= 0 or starting_cash % PAISE:
            raise ValueError("starting cash must be above 0, in whole paise")
        cash = Money(money(starting_cash))
        self.refresh()
        others = self._purses(other_cash or {})
        if self.unproven:
            raise ToolError("An order's outcome isn't confirmed yet. Try again in a moment.")
        if differences := self.reconcile():
            raise ToolError(f"The books don't match, so nothing was reset: {differences[0]}.")
        book, ledger = self._book, self._ledger
        self._use_day_of(self._now())
        # Today's loss stays counted, or a reset would be a way around the daily loss limit.
        lost = max(ZERO, book.day_start_equity - self._equity())
        before = {"starting_cash": str(self.starting_cash), "equity": str(self._equity())}
        self._cancel_all(
            self._working(),
            ReasonCode.ACCOUNT_RESET,
            "Cancelled because the practice account was reset.",
        )

        def close(
            postings: Postings, currency: str, symbol: str | None = None, shares: int = 0
        ) -> Entry:
            entry = Entry(
                sequence=ledger.next_sequence,
                at=self._now(),
                session=book.session,
                postings=postings,
                kind="RESET",
                operator=who,
                reason=why,
                symbol=symbol,
                shares=shares,
                currency=currency,
            )
            ledger.post(entry)
            return entry

        for symbol, held in sorted(book.positions.items()):
            cost = Decimal(held.cost)
            postings = {POSITION + symbol: -cost, "capital": cost}
            entry = close(postings, held.currency, symbol, -held.quantity)
            self._emit("LedgerCorrected", {"entry": entry.to_state()})
        now_in, _ = ledger.replay()

        def start(purse: _Purse) -> Postings:
            wanted = {"cash": purse.cash, "charges": ZERO, "realised": ZERO, "capital": -purse.cash}
            currency = purse.cash.currency
            moves = {name: Decimal(v) - now_in.get(name, currency) for name, v in wanted.items()}
            return {name: amount for name, amount in moves.items() if amount}

        for currency in sorted(book.purses.keys() - {RUPEES} - others.keys()):  # none of it now
            others[currency] = _Purse.of(Money(0, currency), book.purses[currency].rate)
        for currency, purse in sorted(others.items()):
            if postings := start(purse):
                entry = close(postings, currency)
                self._emit("LedgerCorrected", {"entry": entry.to_state()})
        own = _Purse.of(cash)
        entry = close(start(own), RUPEES)
        book.purses = {RUPEES: own, **others}
        book.positions, book.auto_fills = {}, {}
        book.peak_equity = self._equity()
        book.day_start_equity = book.peak_equity + lost
        self._reset_at = entry.at
        self._emit(
            "AccountReset",
            {
                "entry": entry.to_state(),
                "starting_cash": str(cash),
                "before": before,
                "operator": who,
                "reason": why,
            },
        )
        return self._snapshot()

    def _purses(self, cash: Mapping[str, Decimal]) -> dict[str, _Purse]:
        """New purses beside the rupees, each with its rate."""
        purses = {}
        for currency, amount in cash.items():
            if currency not in CURRENCIES or currency == RUPEES:
                raise ValueError(f"an account can't have {currency!r} beside rupees")
            if not amount.is_finite() or amount < 0 or amount % PAISE:
                raise ValueError(f"starting cash in {currency} must be 0 or more, in whole cents")
            rate = self._rate(currency)
            if rate is None:
                raise ToolError(f"There is no exchange rate for {currency}, so none can be held.")
            purses[currency] = _Purse.of(Money(amount, currency), rate)
        return purses

    def open_purse(self, currency: str, amount: Decimal, *, reason: str) -> None:
        """Give an account its first cash in ``currency``, once, when a market opens to it.

        It is neither a profit nor a way around a limit: the day's loss stays the same amount, and
        the fall from the peak the same share. Does nothing without a rate or while the books don't
        match, so that the next use of the account tries again.
        """
        book = self._book
        if currency in book.purses or self._rate(currency) is None or self.reconcile():
            return
        before = self._equity()
        book.purses |= self._purses({currency: amount})
        entry = Entry(
            sequence=self._ledger.next_sequence,
            at=self._now(),
            session=book.session,
            postings={"cash": amount, "capital": -amount},
            kind="GRANT",
            operator=SYSTEM.id,
            reason=reason,
            currency=currency,
        )
        self._ledger.post(entry)
        added = self._equity() - before
        book.day_start_equity += added
        # Not by the amount alone, or the same fall would be a smaller share and allow more.
        more = (before + added) / before if before > 0 else Decimal(1)
        book.peak_equity = max(money(book.peak_equity * more), self._equity())
        self._emit("LedgerCorrected", {"entry": entry.to_state(), "added": str(added)})

    # --- reading --------------------------------------------------------------------------------

    def risk(self) -> RiskView:
        """Every risk limit and how much of it is used now."""
        self.refresh()
        book = self._book
        exposure, sectors, _ = self._committed()
        return RiskView(
            limits_version=self._limits.version,
            limits=limit_uses(
                self._limits,
                equity=self._equity(),
                day_start_equity=book.day_start_equity,
                peak_equity=book.peak_equity,
                exposure=exposure,
                sectors=sectors,
                auto_fills=book.auto_fills,
            ),
            exceptions=sorted(self._limits.instrument_rules),
            trading_state=self._state,
            trading_state_reason=self._state_reason,
            synthetic=self._synthetic,
            as_of=book.session,
        )

    def day_result(self) -> DayResult:
        """What the account lost in its newest session, beside the limit that stops trading."""
        self.refresh()
        book = self._book
        return DayResult(
            session=book.opened or book.session,
            loss=book.day_start_equity - self._equity(),
            limit=self._limits.max_daily_loss,
        )

    def use(self) -> AccountUse:
        """What counts towards the total of the company, as the account stands now.

        A stop saves this too, so it needs nothing that can fail: a waiting market order counts at
        the last price, without slippage.
        """
        book = self._book
        waiting = (
            self._in_rupees(
                (o.price or (not o.triggered and o.trigger_price) or o.last_price) * o.remaining,
                currency_of(o.symbol),
            )
            for o in self._working()
            if o.side == "BUY"
        )
        held = (self._in_rupees(p.value, p.currency) for p in book.positions.values())
        return AccountUse(
            day=book.opened or book.session,
            at_stake=sum(held, sum(waiting, ZERO)),
            loss=book.day_start_equity - self._equity(),
        )

    def equity(self) -> Decimal:
        """Everything the account has, in rupees by the newest rates. The limits go by it."""
        self.refresh()
        return self._equity()

    def snapshot(self) -> AccountSnapshot:
        self.refresh()
        return self._snapshot()

    def _snapshot(self) -> AccountSnapshot:
        book = self._book
        now = self._now()
        day = self._settled_on(now, self._order_day(now)[0])
        worth, equity = self._worth(), self._equity()
        positions = [
            PositionView(
                symbol=symbol,
                currency=p.currency,
                quantity=p.quantity,
                average_price=money(p.cost / p.quantity) if p.quantity else ZERO,
                last_price=p.last_price,
                market_value=p.value,
                unrealised_pnl=p.value - p.cost,
                sellable_quantity=self._sellable(symbol, day),
                priced_on=book.abroad.get(self._code(symbol)),
            )
            for symbol, p in sorted(book.positions.items())
        ]
        began = self._reset_at
        newest = [o for o in book.orders.values() if began is None or o.placed_at >= began][::-1]
        shown = [o for i, o in enumerate(newest) if i < SHOW_ORDERS or o.working]
        halted = self._state == "HALTED"
        balances = [
            BalanceView(
                currency=currency,
                cash=purse.cash,
                equity=worth[currency],
                starting_cash=purse.starting,
                realised_pnl=purse.realised,
                unrealised_pnl=sum(
                    (p.value - p.cost for p in book.positions.values() if p.currency == currency),
                    ZERO,
                ),
                charges_paid=purse.charges,
            )
            for currency, purse in book.purses.items()
        ]
        cash = sum((self._in_rupees(p.cash, c) for c, p in book.purses.items()), ZERO)
        rates = [
            RateView(
                currency=currency,
                rate=purse.rate.value,
                as_of=purse.rate.as_of,
                source=purse.rate.source,
                synthetic=purse.rate.synthetic,
            )
            for currency, purse in book.purses.items()
            if currency != RUPEES
        ]
        total = TotalView(equity=equity, cash=cash, holdings=equity - cash, rates=rates)
        return AccountSnapshot(
            **balances[0].model_dump(exclude={"currency"}),
            balances=balances,
            total=total if rates else None,
            positions=positions,
            orders=[self._view(o) for o in shown],
            limits=self._limits,
            trading_state=self._state,
            trading_state_reason=self._state_reason,
            kill_switch=KillSwitchView(
                engaged=halted, reason=self._state_reason if halted else None
            ),
            synthetic=self._synthetic,
            as_of=book.session,
            fills_in="CLOSE" if self._open is None else self._kind(self._open),
            reset_at=began,
        )

    def _view(self, order: Order) -> OrderView:
        return order.view(synthetic=self._synthetic)

    def drain_events(self) -> list[DomainEvent]:
        """The events since the last call, oldest first. Each is handed out once."""
        events, self._events = self._events, []
        return events

    @property
    def pending_events(self) -> tuple[DomainEvent, ...]:
        return tuple(self._events)

    # --- sessions -------------------------------------------------------------------------------

    def refresh(self) -> None:
        """Move to the provider's newest session, one session at a time.

        Each step settles shares, marks prices, tries waiting orders and checks the losses. Sessions
        of several markets come in the order in which they closed.
        """
        self._leave_closed_markets()
        due = [*self._closes_at_home(), *self._closes_abroad()]
        for each in sorted(due, key=lambda closes: closes[:2]):
            if each.code:
                self._start_session_abroad(each)
            else:
                self._start_session(each.day, each.prices, each.actions)
        self._go_ex()
        self._mark_rates()

    def _leave_closed_markets(self) -> None:
        for order in self._working():
            if self._is_closed(order.symbol):
                name = US_MARKETS[self._code(order.symbol)].name
                why = f"Cancelled because {name} was switched off here."
                self._cancel(order, ReasonCode.NOT_TRADABLE, why)

    def _closes_at_home(self) -> list[_Closes]:
        book = self._book
        try:
            newest = max(self._provider.last_session(), self._traded_on or book.session)
        except NoPrices:
            if book.positions or self._working():
                raise
            return []  # an account with nothing at stake has nothing to mark
        if newest <= book.session:
            return []
        if book.session == _NO_SESSION:  # its first stored price: it starts like a new account
            book.session = self._day = newest
            return []
        symbols, after = self._at_stake(""), book.session + timedelta(days=1)
        found: list[_Closes] = []
        actions: list[ShareAction] = []
        if symbols:
            closes = self._provider.raw_closes(symbols, start=after, end=newest)
            actions = self._provider.share_actions(symbols, after, newest)
            for day, row in zip(closes.index, closes.to_numpy(dtype=float), strict=True):
                prices = {
                    s: money(p)
                    for s, p in zip(closes.columns, row, strict=True)
                    if _is_price(float(p))
                }
                found.append(_Closes(day.date(), "", prices, actions))
        elif book.abroad:  # what it has there moves on each of these days, so none is passed over
            days = (after + timedelta(days=n) for n in range((newest - after).days))
            found = [_Closes(day, "", {}, []) for day in days if self._is_session(day)]
        if not found or found[-1].day < newest:
            found.append(_Closes(newest, "", {}, actions))
        return found

    def _is_session(self, day: date) -> bool:
        if self._rules is None:
            return self._calendar.is_session(day)
        return self._rules.calendar.session(day) is not None

    def _behind_abroad(self) -> bool:
        open_to_it, known = self._abroad or {}, self._book.abroad
        return any(open_to_it[c].last_session() > known[c] for c in open_to_it.keys() & known)

    def _closes_abroad(self) -> list[_Closes]:
        book, found = self._book, list[_Closes]()
        for code, market in (self._abroad or {}).items():
            if US_MARKETS[code].currency not in book.purses:
                continue  # it can have nothing there
            newest, known = market.last_session(), book.abroad.get(code)
            if known is None:
                book.abroad[code] = newest
            elif newest > known:
                symbols = self._at_stake(code)
                closes = (
                    market.closes(symbols, known + timedelta(days=1), newest) if symbols else {}
                )
                found += [_Closes(day, code, dict(prices), []) for day, prices in closes.items()]
                if newest not in closes:
                    found.append(_Closes(newest, code, {}, []))
        return found

    def _at_stake(self, code: str) -> list[str]:
        """The shares of one market that are held or waited for."""
        every = {o.symbol for o in self._working()} | set(self._book.positions)
        return sorted(symbol for symbol in every if self._code(symbol) == code)

    def _refresh_if_possible(self) -> None:
        with suppress(ToolError, OSError):
            self.refresh()

    def _start_session(
        self, day: date, prices: Mapping[str, Decimal], actions: Iterable[ShareAction]
    ) -> None:
        book = self._book
        before = book.session
        if book.opened != day:
            book.day_start_equity = self._equity()
        book.session = self._day = day
        book.opened = self._shut = None
        bought = self._bought_in(day)  # during the day, before this close
        for symbol, position in book.positions.items():
            position.bought_this_session = bought.get(symbol, 0)
        for action in actions:
            if before < action.ex_date <= day and not self._went_ex(action):
                self._split(action)
        book.went_ex = [ex for ex in book.went_ex if ex.ex_date > day]
        prices = {symbol: self._in_new_shares(symbol, price) for symbol, price in prices.items()}
        for symbol, position in book.positions.items():
            position.last_price = prices.get(symbol, position.last_price)
        self._mark_rates()
        self._ledger.fold(day)
        equity = self._equity()
        book.peak_equity = max(book.peak_equity, equity)
        self._emit(
            "SessionStarted",
            {
                "session": day.isoformat(),
                "previous_session": before.isoformat(),
                "day_start_equity": str(book.day_start_equity),
                "equity": str(equity),
                "peak_equity": str(book.peak_equity),
            },
        )
        self._try_waiting("", day, prices)

    def _start_session_abroad(self, closes: _Closes) -> None:
        """The same in a market outside India. The account's own day goes on."""
        book, (day, code, prices, _) = self._book, closes
        book.abroad[code] = day
        self._days_abroad[code] = day, None
        for symbol, position in book.positions.items():
            position.last_price = prices.get(symbol, position.last_price)
        self._mark_rates()
        book.peak_equity = max(book.peak_equity, self._equity())
        self._try_waiting(code, day, prices)

    def _try_waiting(self, code: str, day: date, prices: Mapping[str, Decimal]) -> None:
        """Let the closes of a session fill the orders that wait for them, and end the others."""
        # Before the orders are tried: a crash that breaks a limit must stop them filling.
        self._stop_on_loss()
        known_from = self._known_from(day, code)
        waiting = [o for o in self._working() if self._code(o.symbol) == code]
        for order in waiting if self._fills_from == "closes" else ():
            price = prices.get(order.symbol)
            if price is not None and order.working:
                previous, order.last_price = order.last_price, price
                if order.asked_at < known_from:
                    if order.fills_in is not None:
                        order.fills_in, order.fills_on = "CLOSE", day
                    self._try_fill(order, price, previous)
            if self._rules_of(code) is not None and order.working and order.asked_at < known_from:
                order.move(OrderState.EXPIRED)
                order.reason = f"It didn't fill in the session of {day}, so it has ended."
                self._emit("OrderExpired", {"order": order.to_state()})
        self._stop_on_loss()

    def _known_from(self, day: date, code: str = "") -> datetime:
        """From when on ``day`` its price is partly known, so that a new order is for the next."""
        usual = datetime.combine(day, CLOSE_PRICE_FROM, tzinfo=IST)
        if code:
            usual = close_for(f"{code}:", day) - CLOSE_PRICE_WINDOW
        if (rules := self._rules_of(code)) is None:
            return usual
        try:
            session = rules.calendar.session(day)
        except ToolError:  # no holiday list for that year
            return usual
        if session is None:
            return usual
        return session.close - (CLOSE_PRICE_WINDOW if self._fills_from == "closes" else timedelta())

    def _use_day_of(self, now: datetime) -> None:
        """Set the day an order placed now is for, and whether it can be placed at all."""
        self._day, self._shut = self._order_day(now)
        for code in self._abroad or {}:
            self._days_abroad[code] = self._order_day(now, code)

    def _order_day(self, now: datetime, code: str = "") -> tuple[date, str | None]:
        """The day an order placed at ``now`` is for, and why it can't be placed, if it can't."""
        if (rules := self._rules_of(code)) is None:
            return self._book.session, None
        day = now.astimezone(US_MARKETS[code].time_zone if code else IST).date()
        shut = rules.shut(day)
        practising = not code and self._open is not None and self._open.practice
        if practising if shut is not None else now >= self._known_from(day, code):
            try:
                day, shut = rules.calendar.add_sessions(day, 1), None
            except ToolError as error:
                shut = shut or str(error)
        return day, shut

    # --- one market or another --------------------------------------------------------------------

    def _code(self, symbol: str) -> str:
        """The code of a market that has days of its own in this account, and empty for the others:
        those go by the account's own session."""
        market = None if self._abroad is None else market_abroad(symbol)
        return "" if market is None else market.code

    def _market(self, symbol: str) -> MarketAbroad | None:
        return (self._abroad or {}).get(self._code(symbol))

    def _is_closed(self, symbol: str) -> bool:
        """Whether its market was closed to the account since."""
        return bool(self._code(symbol)) and self._market(symbol) is None

    def _rules_of(self, code: str) -> ExchangeRules | None:
        return (self._abroad or {})[code].rules if code else self._rules

    def _session_of(self, symbol: str) -> date:
        """The newest session of its market."""
        if (market := self._market(symbol)) is None:
            return self._book.session
        return self._book.abroad.get(self._code(symbol)) or market.last_session()

    def _day_of(self, symbol: str) -> tuple[date, str | None]:
        """The day whose rules count for it now, and why no order can be placed for it, if so."""
        if not (code := self._code(symbol)):
            return self._day, self._shut
        return self._days_abroad.get(code) or (self._session_of(symbol), None)

    def _bought_in(self, session: date) -> dict[str, int]:
        """What can't be sold on the day of that session, because it was bought on it."""
        bought = self._ledger.bought_in(session)
        return {symbol: n for symbol, n in bought.items() if not _same_day_selling(symbol)}

    # --- splits and bonuses -----------------------------------------------------------------------

    def _due(self, *also: str) -> list[ShareAction]:
        """What went ex after the newest session, up to today, and isn't in the books yet.

        For the stocks held or waited for, and those in ``also``.
        """
        session, today = self._book.session, self._now().astimezone(IST).date()
        # shortcut: India only. The made-up US shares never split; real ones need it here (#266).
        symbols = sorted({*self._at_stake(""), *(s for s in also if not self._code(s))})
        if self._rules is None or today <= session or not symbols:
            return []
        found = self._provider.share_actions(symbols, session + timedelta(days=1), today)
        return [action for action in found if not self._went_ex(action)]

    def _go_ex(self, *also: str) -> None:
        """Make them now, before the day's first price, so that no old share meets a new price."""
        for action in self._due(*also):
            self._book.went_ex.append(_Ex(action.symbol, action.ex_date, _ratio(action)))
            self._split(action)

    def _went_ex(self, action: ShareAction) -> bool:
        return any(
            (ex.symbol, ex.ex_date) == (action.symbol, action.ex_date) for ex in self._book.went_ex
        )

    def _in_new_shares(self, symbol: str, price: Decimal) -> Decimal:
        """A close from before a split that is already in the books, for one share after it."""
        for ex in self._book.went_ex:
            if ex.symbol == symbol:
                price = money(price * ex.ratio.denominator / ex.ratio.numerator)
        return price

    def _split(self, action: ShareAction) -> None:
        """Turn the shares held into the new number, and drop orders priced before the change."""
        book, symbol = self._book, action.symbol
        ratio = _ratio(action)
        # Every waiting order, however recent: it was priced and sized against the old shares.
        self._cancel_all(
            [o for o in self._working() if o.symbol == symbol],
            ReasonCode.CORPORATE_ACTION,
            f"Cancelled because {symbol} had a split or bonus. Place it again.",
        )
        position = book.positions.get(symbol)
        if position is None:
            return
        due = position.quantity * ratio
        quantity = due.numerator // due.denominator
        part = due - quantity
        price = money(position.last_price * ratio.denominator / ratio.numerator)
        postings: Postings = {}
        if part:  # part of a share is paid out in cash
            released = money(position.cost * part.numerator / part.denominator / _decimal(due))
            cash = money(price * part.numerator / part.denominator)
            postings = {POSITION + symbol: -released, "cash": cash, "realised": released - cash}
        entry = Entry(
            sequence=self._ledger.next_sequence,
            at=self._now(),
            session=book.session,
            postings=postings,
            kind="SPLIT",
            symbol=symbol,
            shares=quantity - position.quantity,
            currency=position.currency,
        )
        self._ledger.post(entry)
        self._apply(entry)
        position.quantity, position.last_price = quantity, price
        if quantity == 0:
            del book.positions[symbol]
        self._emit("SharesSplit", {"ratio": str(ratio), "entry": entry.to_state()})

    # --- prices and fills -----------------------------------------------------------------------

    def _quote(self, symbol: str) -> Decimal | None:
        """The close in the newest session, or None if the stock didn't trade then.

        With :meth:`use_trades`, its last trade, or None if that is missing or too old.
        """
        if self._fills_from == "trades":
            return self._traded.get(symbol)
        session = self._session_of(symbol)
        if (market := self._market(symbol)) is not None:
            return market.closes([symbol], session, session).get(session, {}).get(symbol)
        closes = self._provider.raw_closes([symbol], start=session, end=session)
        for price in closes.to_numpy(dtype=float)[:, 0]:
            if _is_price(float(price)):
                return self._in_new_shares(symbol, money(float(price)))
        return None

    def unpriced(self) -> list[str]:
        """Stocks held that have no price an order could be checked against now. Those of a market
        abroad that is closed to the account, or has no more days, are left out: none can be
        ordered, and no price will come."""
        self.refresh()
        now = self._now()
        held = [s for s in sorted(self._book.positions) if self._goes_on(now, s)]
        return [s for s in held if not self._is_fresh(now, s) or self._quote(s) is None]

    def _goes_on(self, now: datetime, symbol: str) -> bool:
        """False for a share abroad whose market is closed to the account, or has no holiday list
        for its next session."""
        if not (code := self._code(symbol)):
            return True
        if (market := self._market(symbol)) is None:
            return False
        try:
            market.rules.calendar.add_sessions(now.astimezone(US_MARKETS[code].time_zone).date(), 1)
        except ToolError:
            return False
        return True

    def _is_fresh(self, now: datetime, symbol: str) -> bool:
        """Whether the newest session of its market is recent enough by the clock."""
        day, allowed = self._session_of(symbol), self._limits.max_price_age_sessions
        if (market := self._market(symbol)) is not None:
            zone = US_MARKETS[self._code(symbol)].time_zone
            return is_fresh(market.rules.calendar, day, now, zone, allowed)
        if day > now.astimezone(IST).date():
            return False
        latest = self._calendar.last_completed_session(now)
        for _ in range(allowed):
            if day >= latest:
                return True
            day = self._calendar.next_session(day)
        return day >= latest

    def _sector_of(self) -> dict[str, str]:
        """Sector by symbol, for every stock the provider lists in this session."""
        if self._sectors is None or self._sectors[0] != self._book.session:
            found = {i.symbol: i.sector for i in listings(self._provider)}
            for market in (self._abroad or {}).values():
                found |= {i.symbol: i.sector for i in market.instruments()}
            self._sectors = (self._book.session, found)
        return self._sectors[1]

    def _limits_on_day(self, symbol: str) -> RiskLimits:
        """The account's limits, with what the exchange has set for ``symbol`` on that day."""
        if self._is_closed(symbol) or (rules := self._rules_of(self._code(symbol))) is None:
            return self._limits
        rule = rules.rule(symbol, self._day_of(symbol)[0])
        return self._limits if rule is None else with_rule(self._limits, symbol, rule)

    def _exchange_denial(self, symbol: str) -> Denial | None:
        if (rules := self._rules_of(self._code(symbol))) is None:
            return None
        day, shut = self._day_of(symbol)
        if shut is not None:
            return Denial(ReasonCode.NO_SESSION, shut)
        if rules.rule(symbol, day) is None:
            return Denial(
                ReasonCode.NOT_TRADABLE, f"{symbol} isn't on the exchange's list for {day}."
            )
        return None

    def _market_price(self, symbol: str, last: Decimal, side: Side) -> Decimal:
        return market_price(
            last, side, self._slippage_bps, self._limits_on_day(symbol).tick(symbol)
        )

    def _expected_price(self, order: Order) -> Decimal:
        """The price used for limits and cash. For buys it is the most the order should pay."""
        if order.price is not None:
            return order.price
        waiting = None if order.triggered else order.trigger_price
        return self._market_price(order.symbol, waiting or order.last_price, order.side)

    def _fill_price(self, order: Order, last: Decimal, previous: Decimal | None) -> Decimal | None:
        """The price this order fills at when the stock is at ``last``, or None to keep waiting."""
        buying = order.side == "BUY"
        if order.trigger_price is not None and not order.triggered:
            if last < order.trigger_price if buying else last > order.trigger_price:
                return None
            order.triggered = True
            self._emit("OrderTriggered", {"order": order.to_state()})
        price = last
        if order.price is None:
            price = self._market_price(order.symbol, last, order.side)
        elif last > order.price if buying else last < order.price:
            return None
        reason = None if previous is None else self._band_block(order, last, previous)
        if reason is not None:
            self.blocked[reason] += 1
            return None
        return price

    def _band_block(self, order: Order, last: Decimal, previous: Decimal) -> BlockReason | None:
        """Closed at the circuit limit: only sellers are left at the bottom, buyers at the top."""
        limits = self._limits_on_day(order.symbol)
        band, tick = limits.band(order.symbol), limits.tick(order.symbol)
        return band_block(order.side, last, *band_limits(previous, band, tick))

    def _cost(
        self, order: Order, quantity: int, price: Decimal, day: date | None = None
    ) -> Decimal:
        """The charges on a fill of ``order``, in the currency of its stock: the exchange's rates of
        the day, when there are. ``day`` is the one of a waiting order abroad."""
        currency, rules = currency_of(order.symbol), self._rules_of(self._code(order.symbol))
        if rules is None and currency == RUPEES:
            dp = order.side == "BUY" or not self._sold_on_day(order.symbol)
            value = money(price) * quantity
            return broker_charges(self._day, order.side, value, self._cost_name, dp=dp).total
        price = money(price)
        if price <= 0:  # no price yet, and the checks refuse the order for that
            return ZERO
        trade = ChargeableTrade(
            day=day or self._day_of(order.symbol)[0],
            instrument_id=rules.instrument(order.symbol) if rules else InstrumentId(order.symbol),
            side=order.side,
            quantity=Quantity(quantity),
            price=Price(price, currency),
        )
        charges = rules.charges.charges(trade) if rules else charges_on(trade)
        if not charges.items:
            return ZERO
        total = Money(charges.total, currency)  # refuses the charges of another market
        if order.side == "SELL" and self._sold_on_day(order.symbol):
            total -= charges.dp  # once for each stock and day
        return Decimal(total)

    def _sold_on_day(self, symbol: str) -> bool:
        return any(
            entry.session == self._day
            and entry.fill is not None
            and (entry.fill.side, entry.fill.symbol) == ("SELL", symbol)
            for entry in self._ledger.entries
        )

    def _try_fill(self, order: Order, last: Decimal, previous: Decimal | None) -> None:
        price = self._fill_price(order, last, previous)
        if price is None:
            return
        quantity, now = order.remaining, self._now()
        # Prices, holdings and limits may have moved since the order was accepted.
        try:
            context = self._context(order, last, now, price=price)
        except NoRates as error:
            if not self._code(order.symbol):
                raise
            # One order that can't be charged must not hold up the whole account.
            self._cancel(order, ReasonCode.NOT_TRADABLE, f"Not filled when it was due. {error}")
            return
        denial = decide(context, FILL_CHECKS)
        if denial is not None:
            self._cancel(order, denial.code, f"Not filled when it was due. {denial.reason}")
            return
        this_fill = fill_id(order.id, order.filled_quantity)
        if self._ledger.has_fill(this_fill):
            # The order has lost a fill that the books have. Book nothing twice, and stop.
            self._halt(f"The books don't match: fill {this_fill} is already booked.", SYSTEM)
            return
        self._book_fill(order, quantity, price, context.charges, last)

    def _book_fill(
        self, order: Order, quantity: int, price: Decimal, charges: Decimal, last: Decimal
    ) -> None:
        book, now = self._book, self._now()
        this_fill = fill_id(order.id, order.filled_quantity)
        currency = currency_of(order.symbol)
        fill = Fill(
            order.id, order.symbol, order.side, quantity, price, charges, this_fill, currency
        )
        position = book.positions.get(order.symbol) or _Position(
            Money(0, currency), sector=order.sector
        )
        entry = Entry(
            sequence=self._ledger.next_sequence,
            at=now,
            session=self._day_of(order.symbol)[0],
            postings=fill.postings(position.quantity, position.cost),
            kind="FILL",
            fill=fill,
            currency=currency,
        )
        order.fill(quantity, price, fill.charges, entry.sequence, entry.session)
        if order.fills_in in ("DAY", "PRACTICE"):
            order.filled_at = now
        self._ledger.post(entry)
        position.quantity += quantity if order.side == "BUY" else -quantity
        settles = not _same_day_selling(order.symbol)
        if order.side == "BUY" and entry.session == book.session and settles:
            position.bought_this_session += quantity
        position.last_price = last
        book.positions[order.symbol] = position
        self._apply(entry)
        if position.quantity == 0:
            del book.positions[order.symbol]
        self._emit("OrderFilled", {"order": order.to_state(), "entry": entry.to_state()})
        self._count_auto_fill(order.strategy_id)

    def _apply(self, entry: Entry) -> None:
        book = self._book
        purse = book.purses[entry.currency]
        for account, posted in entry.postings.items():
            amount = Money(posted, entry.currency)
            if account == "cash":
                purse.cash += amount
            elif account == "charges":
                purse.charges += amount
            elif account == "realised":
                purse.realised -= amount  # a profit is a credit
            else:
                book.positions[account.removeprefix(POSITION)].cost += amount

    def _count_auto_fill(self, strategy_id: str | None) -> None:
        if strategy_id is None:
            return
        fills = self._book.auto_fills.get(strategy_id, 0) + 1
        self._book.auto_fills[strategy_id] = fills
        if fills == self._limits.max_auto_fills_per_strategy:
            self._emit("StrategyPaused", {"strategy_id": strategy_id, "fills": fills})

    def _cancel(self, order: Order, code: ReasonCode, reason: str) -> None:
        order.move(OrderState.CANCELED)
        order.reason, order.reason_code = reason, code.value
        self._emit("OrderCanceled", {"order": order.to_state()})

    def _cancel_all(self, orders: Iterable[Order], code: ReasonCode, reason: str) -> None:
        for order in list(orders):
            self._cancel(order, code, reason)

    # --- the facts behind the checks ------------------------------------------------------------

    def _ordered(self, ticket: OrderTicket) -> str:
        symbol = ticket.symbol.strip().upper()
        market = market_abroad(symbol)
        if market is None or market.takes_orders:
            return symbol
        if self._abroad is None:
            is_open = self._rates is not None and us_market_open()
        else:
            is_open = market.code in self._abroad
        if is_open:
            return symbol
        raise ToolError(f"{market.name} takes no orders here. Nothing was placed.")

    def _rate(self, currency: str) -> KnownRate | None:
        """Rupees for one unit on the day of the newest session. None if that isn't known."""
        book = self._book
        day = max(book.opened or book.session, *book.abroad.values(), date.min)
        rate = None if self._rates is None else self._rates(currency, day)
        if isinstance(rate, Decimal):
            rate = KnownRate(rate)
        return rate if rate is not None and rate.value.is_finite() and rate.value > 0 else None

    def _mark_rates(self) -> None:
        """Where no newer rate is known the last one stays, so that a stop never needs one."""
        for currency, purse in self._book.purses.items():
            if currency != RUPEES:
                purse.rate = self._rate(currency) or purse.rate

    def _in_rupees(self, amount: Decimal, currency: str) -> Decimal:
        """For the limits only. No cash is ever changed from one currency into another."""
        if currency == RUPEES:
            return Decimal(amount)
        if (purse := self._book.purses.get(currency)) is None:
            raise CurrencyMismatch(f"There is no rate to count {currency} in rupees.")
        return money(amount * purse.rate.value)

    def _build(
        self, ticket: OrderTicket, last: Decimal | None, strategy_id: str | None, now: datetime
    ) -> Order:
        symbol = self._ordered(ticket)
        return Order(
            id="",
            symbol=symbol,
            side=ticket.side,
            quantity=ticket.quantity,
            order_type=ticket.order_type,
            price=ticket.price,
            trigger_price=ticket.trigger_price,
            client_order_id=ticket.client_order_id,
            strategy_id=strategy_id,
            sector=self._sector_of().get(symbol, ""),
            limits_version=self._limits.version,
            placed_at=now,
            last_price=last or ZERO,
        )

    def _context(
        self, order: Order, last: Decimal | None, now: datetime, price: Decimal | None = None
    ) -> RiskContext:
        """The facts for ``order``, leaving the order itself out of what is already committed."""
        book, symbol = self._book, order.symbol
        settled_on = self._settled_on(now, self._day)
        price = price or self._expected_price(order)
        value = price * order.remaining
        exposure, sectors, reserved = self._committed(order)
        held, currency = book.positions.get(symbol), currency_of(symbol)
        market, rate = self._market(symbol), None if currency == RUPEES else self._rate(currency)
        purse = book.purses.get(currency) or _Purse.of(Money(0, currency))
        second = now - timedelta(seconds=1)
        company, today = self._company, book.opened or book.session
        if company is not None and company.day is not None and company.day < today:
            company = replace(company, loss=ZERO)  # the others lost it on an earlier day
        return RiskContext(
            limits=self._limits_on_day(symbol),
            trading_state=self._state,
            trading_state_reason=self._state_reason,
            exchange_denial=self._exchange_denial(symbol),
            symbol=symbol,
            side=order.side,
            quantity=order.remaining,
            price=order.price,
            # Once triggered, only the limit price counts.
            trigger_price=None if order.triggered else order.trigger_price,
            value=value,
            charges=self._cost(order, order.remaining, price),
            last=last,
            session=self._session_of(symbol),
            loss_session=book.session,
            listed=symbol in self._sector_of(),
            simulated_ok=(market or self._provider).synthetic == self._synthetic,
            fresh=self._is_fresh(now, symbol),
            equity=self._equity(),
            day_start_equity=book.day_start_equity,
            peak_equity=book.peak_equity,
            free_cash=Decimal(purse.cash) - reserved.get(currency, ZERO),
            held=held.quantity if held else 0,
            sellable=self._sellable(symbol, settled_on, order) if held else 0,
            bought_this_session=self._unsettled(symbol, settled_on) if held else 0,
            sector=order.sector,
            # NSE and BSE shares of one company count together, or a second listing would double
            # the limit.
            symbol_exposure=sum(
                (v for name, v in exposure.items() if company_of(name) == company_of(symbol)),
                ZERO,
            ),
            sector_exposure=sum(
                (v for name, v in exposure.items() if sectors[name] == order.sector), ZERO
            ),
            gross_exposure=sum(exposure.values(), ZERO),
            # Orders refused for being too fast don't count, or a retry loop would never end.
            # A change counts as a new order does, or changing one could be done at any speed.
            recent_orders=sum(
                o.asked_at > second and o.reason_code != ReasonCode.ORDER_RATE
                for o in book.orders.values()
            )
            + sum(at > second for at in self._changes),
            strategy_id=order.strategy_id,
            strategy_fills=book.auto_fills.get(order.strategy_id or "", 0),
            names=frozenset(exposure),
            company=company,
            currency=currency,
            rate=None if rate is None else rate.value,
        )

    def _committed(
        self, leaving_out: Order | None = None
    ) -> tuple[dict[str, Decimal], dict[str, str], dict[str, Decimal]]:
        """Holdings plus waiting buys in rupees by stock, their sectors, and the cash those buys
        hold in each currency."""
        exposure: dict[str, Decimal] = {}
        sectors: dict[str, str] = {}
        reserved: dict[str, Decimal] = {}
        for name, p in self._book.positions.items():
            exposure[name], sectors[name] = self._in_rupees(p.value, p.currency), p.sector
        for other in self._working():
            if other.side == "BUY" and other is not leaving_out:
                at_most = self._expected_price(other)
                worth, currency = at_most * other.remaining, currency_of(other.symbol)
                day = other.fills_on if self._code(other.symbol) else None
                needed = worth + self._cost(other, other.remaining, at_most, day)
                reserved[currency] = reserved.get(currency, ZERO) + needed
                exposure[other.symbol] = exposure.get(other.symbol, ZERO) + self._in_rupees(
                    worth, currency
                )
                sectors.setdefault(other.symbol, other.sector)
        return exposure, sectors, reserved

    def _working(self) -> list[Order]:
        return [o for o in self._book.orders.values() if o.state in WORKING]

    def _settled_on(self, now: datetime, day: date) -> date:
        """The day whose settled shares an order for ``day`` can sell. An order from the evening is
        for the next session, but the shares bought that day haven't settled yet."""
        return day if self._rules is None else min(day, now.astimezone(IST).date())

    def _unsettled(self, symbol: str, day: date) -> int:
        """Shares that can't be sold on ``day``, because they were bought on it."""
        if _same_day_selling(symbol):
            return 0
        if day <= self._book.session:
            return self._book.positions[symbol].bought_this_session
        return self._ledger.bought_in(day).get(symbol, 0)

    def _sellable(self, symbol: str, day: date, leaving_out: Order | None = None) -> int:
        """Shares settled by ``day`` and not already promised to a waiting sell."""
        position = self._book.positions[symbol]
        promised = sum(
            o.remaining
            for o in self._working()
            if o.side == "SELL" and o.symbol == symbol and o is not leaving_out
        )
        return position.quantity - self._unsettled(symbol, day) - promised

    def _worth(self) -> dict[str, Money]:
        """Cash and holdings in each currency."""
        worth = {currency: purse.cash for currency, purse in self._book.purses.items()}
        for position in self._book.positions.values():
            worth[position.currency] += position.value
        return worth

    def _equity(self) -> Decimal:
        """All of it in rupees."""
        return sum((self._in_rupees(v, currency) for currency, v in self._worth().items()), ZERO)

    # --- trading state --------------------------------------------------------------------------

    def _loss_breach(self) -> Denial | None:
        book = self._book
        return loss_denial(
            self._limits, self._equity(), book.day_start_equity, book.peak_equity, book.session
        )

    def _stop_on_loss(self) -> None:
        if self._state == "ACTIVE" and (breach := self._loss_breach()) is not None:
            self._halt(breach.reason, _rule(breach))

    def _halt(self, reason: str, actor: Actor) -> None:
        if self._state != "HALTED" or self._state_reason != reason:
            self._move_state("HALTED", reason, actor)
        else:
            self._cancel_untaken(self._working())

    def _move_state(self, to: TradingState, reason: str, actor: Actor) -> None:
        """Every change of the state goes through here, and each one makes one event."""
        change = change_state(self._state, to, actor=actor, reason=reason, working=self._working())
        self._state, self._state_reason = to, None if to == "ACTIVE" else reason
        self._emit(
            "TradingStateChanged",
            {
                "from": change.before,
                "to": to,
                "reason": reason,
                "actor": actor.to_state(),
                "operator": actor.id,  # what events saved before actors existed carry
                "equity": str(self._equity()),
                "peak_equity": str(self._book.peak_equity),
            },
        )
        self._cancel_untaken(change.cancel)

    def _cancel_untaken(self, orders: Iterable[Order]) -> None:
        """Cancel waiting orders because the trading state doesn't take them."""
        if self._state == "REDUCING":
            code, why = ReasonCode.TRADING_REDUCING, "only sells are allowed now"
        else:
            code, why = ReasonCode.TRADING_HALTED, "paper trading was stopped"
        self._cancel_all(orders, code, f"Cancelled because {why}.")

    # --- books ----------------------------------------------------------------------------------

    def reconcile(self) -> list[Difference]:
        """Work out cash and holdings again from the ledger's fills, and list what differs.

        An empty list means the books agree. Nothing is changed.
        """
        book = self._book
        balances, problems = self._ledger.replay()
        found = [Difference(field="ledger", expected="consistent", actual=p) for p in problems]

        def compare(name: str, expected: object, actual: object) -> None:
            if expected != actual:
                found.append(Difference(field=name, expected=str(expected), actual=str(actual)))

        for currency in dict.fromkeys((*book.purses, *balances.currencies)):
            purse = book.purses.get(currency) or _Purse.of(Money(0, currency))
            name = "" if currency == RUPEES else f"{currency} "
            compare(f"{name}starting_cash", -balances.get("capital", currency), purse.starting)
            compare(f"{name}cash", balances.get("cash", currency), purse.cash)
            compare(f"{name}charges", balances.get("charges", currency), purse.charges)
            compare(f"{name}realised", -balances.get("realised", currency), purse.realised)
            if purse.cash < 0:
                compare(f"{name}cash", "0 or more", purse.cash)
        bought = self._bought_in(book.session)
        for symbol in sorted(set(balances.shares) | set(book.positions)):
            currency = currency_of(symbol)
            p = book.positions.get(symbol) or _Position(Money(0, currency))
            compare(f"{symbol} currency", currency, p.currency)
            compare(f"{symbol} quantity", balances.shares.get(symbol, 0), p.quantity)
            compare(f"{symbol} cost", balances.get(POSITION + symbol, currency), p.cost)
            compare(f"{symbol} bought this session", bought.get(symbol, 0), p.bought_this_session)
        self._compare_orders(compare)
        return found

    def _compare_orders(self, compare: Callable[[str, object, object], None]) -> None:
        filled: dict[str, int] = {}
        for entry in self._ledger.entries:
            if entry.fill is not None:
                order_id = entry.fill.order_id
                filled[order_id] = filled.get(order_id, 0) + entry.fill.quantity
        # SUBMITTED is normal while core waits for the adapter. A start settles what is left.
        unproven, folded = (OrderState.INITIALIZED, OrderState.UNKNOWN), self._ledger.folded
        for order in self._book.orders.values():  # up to KEEP_ORDERS, on every load
            if order.state in unproven:
                compare(f"order {order.id}", "a proven outcome", order.state.value)
            shares = filled.get(order.id, 0)
            if shares != order.filled_quantity and (
                order.last_fill is None or order.last_fill > folded
            ):
                compare(f"order {order.id} filled", shares, order.filled_quantity)
            if order.state is OrderState.FILLED:
                compare(f"order {order.id} remaining", 0, order.remaining)

    def correct(
        self,
        postings: Mapping[str, Decimal],
        *,
        operator: str | None,
        reason: str | None,
        currency: str = RUPEES,
    ) -> Entry:
        """Put a mistake right with a new, balanced ledger entry. Nothing already posted changes.

        Accounts are ``cash``, ``charges``, ``realised`` and ``position:<SYMBOL>`` for a stock that
        is held. Debits are positive. All of them are in ``currency``.
        """
        who, why = _signed(operator, reason)
        if (purse := self._book.purses.get(currency)) is None:
            raise ValueError(f"the account has nothing in {currency}")
        held = {s: p for s, p in self._book.positions.items() if p.currency == currency}
        allowed = {"cash", "charges", "realised", *(POSITION + s for s in held)}
        unknown = sorted(set(postings) - allowed)
        if unknown or not postings:
            raise ValueError(f"can't correct {', '.join(unknown) or 'nothing'}")
        if Decimal(purse.cash) + postings.get("cash", ZERO) < 0:
            raise ValueError("a correction can't leave cash below 0")
        for symbol, p in held.items():
            if Decimal(p.cost) + postings.get(POSITION + symbol, ZERO) < 0:
                raise ValueError(f"a correction can't leave the cost of {symbol} below 0")
        entry = Entry(
            sequence=self._ledger.next_sequence,
            at=self._now(),
            session=self._book.session,
            postings=dict(postings),
            kind="CORRECTION",
            operator=who,
            reason=why,
            currency=currency,
        )
        self._ledger.post(entry)
        self._apply(entry)
        self._emit("LedgerCorrected", {"entry": entry.to_state()})
        return entry

    def rebuild_from_ledger(self, *, operator: str | None, reason: str | None) -> list[Difference]:
        """Replace stored cash and holdings with the ledger's, and return what was different.

        For an account stopped because its books don't match. It stays stopped. A ledger that is
        itself inconsistent can't be used, and raises.
        """
        who, why = _signed(operator, reason)
        differences = self.reconcile()
        balances, problems = self._ledger.replay()
        if problems:
            raise ToolError(f"The ledger itself is damaged: {problems[0]}")
        if not differences:
            return []
        self._halt(why, Actor(ActorKind.PERSON, who))
        book = self._book
        bought = self._bought_in(book.session)
        for currency in dict.fromkeys((*book.purses, *balances.currencies)):
            if currency not in book.purses:
                book.purses |= self._purses({currency: ZERO})
            book.purses[currency] = _Purse(
                starting=Money(-balances.get("capital", currency), currency),
                cash=Money(balances.get("cash", currency), currency),
                realised=Money(-balances.get("realised", currency), currency),
                charges=Money(balances.get("charges", currency), currency),
                rate=book.purses[currency].rate,
            )
        kept, book.positions = book.positions, {}
        for symbol, quantity in balances.shares.items():
            currency = currency_of(symbol)
            cost = Money(balances.get(POSITION + symbol, currency), currency)
            old = kept.get(symbol) or _Position(
                cost, last_price=money(cost / quantity), sector=self._sector_of().get(symbol, "")
            )
            book.positions[symbol] = _Position(
                cost, quantity, old.last_price, bought.get(symbol, 0), old.sector
            )
        self._emit(
            "BooksRebuilt",
            {
                "differences": [d.model_dump() for d in differences],
                "operator": who,
                "reason": why,
            },
        )
        return differences

    # --- records --------------------------------------------------------------------------------

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None:
            raise ValueError("the clock must return a time with a zone")
        return now.astimezone(UTC)

    def _emit(self, kind: EventType, payload: dict[str, Any]) -> None:
        self._events_made += 1
        self._events.append(
            DomainEvent(
                id=stable_id(self.account_id, "event", self._events_made),
                sequence=self._events_made,
                type=kind,
                at=self._now(),
                account_id=self.account_id,
                payload=payload,
            )
        )

    def _remember(self, order: Order) -> None:
        orders = self._book.orders
        orders[order.id] = order
        if order.client_order_id is not None:
            self._by_client_id[order.client_order_id] = order.id
        if len(orders) <= KEEP_ORDERS:
            return
        # Refused orders go first, so a burst of them can't push out the record of a real one.
        finished = [o for o in orders.values() if not TRANSITIONS[o.state]]
        oldest = next((o for o in finished if o.state is OrderState.DENIED), None)
        oldest = oldest or next(iter(finished), None)
        if oldest is not None:
            del orders[oldest.id]
            if oldest.client_order_id is not None:
                self._by_client_id.pop(oldest.client_order_id, None)
                self._old_client_ids[oldest.client_order_id] = None

    def to_state(self) -> dict[str, Any]:
        """Everything needed to rebuild the account, as plain JSON values with money as strings.

        Events not yet drained are not included. Store them beside this, in one transaction.
        """
        book = self._book
        # Only when they aren't the default, so an account that never used them is saved as before.
        extra: dict[str, Any] = {}
        if self._fills_from != "closes":
            extra["fills_from"] = self._fills_from
        if book.opened is not None:
            extra["opened"] = book.opened.isoformat()
        if self._reset_at is not None:
            extra["reset_at"] = self._reset_at.isoformat()
        if book.went_ex:
            extra["went_ex"] = [
                [ex.symbol, ex.ex_date.isoformat(), str(ex.ratio)] for ex in book.went_ex
            ]
        others = {
            currency: {
                "starting_cash": str(purse.starting),
                "cash": str(purse.cash),
                "realised": str(purse.realised),
                "charges": str(purse.charges),
                **_rate_state(purse.rate),
            }
            for currency, purse in book.purses.items()
            if currency != RUPEES
        }
        if others:
            extra["purses"] = others
        if book.abroad:
            extra["abroad"] = {code: day.isoformat() for code, day in book.abroad.items()}
        return {
            **extra,
            "version": MARKETS_VERSION
            if book.abroad
            else CURRENCIES_VERSION
            if others
            else STATE_VERSION,
            "account_id": self.account_id,
            "synthetic": self._synthetic,
            "starting_cash": str(self.starting_cash),
            "cash": str(book.cash),
            "session": book.session.isoformat(),
            "day_start_equity": str(book.day_start_equity),
            "peak_equity": str(book.peak_equity),
            "realised": str(book.realised),
            "charges": str(book.charges),
            "costs": self._cost_name,
            "slippage_bps": str(self._slippage_bps),
            "limits": self._limits.to_state(),
            "trading_state": {"state": self._state, "reason": self._state_reason},
            "positions": {
                symbol: {
                    "quantity": p.quantity,
                    "cost": str(p.cost),
                    "last_price": str(p.last_price),
                    "bought_this_session": p.bought_this_session,
                    "sector": p.sector,
                    **({} if p.currency == RUPEES else {"currency": p.currency}),
                }
                for symbol, p in book.positions.items()
            },
            "orders": self._finished.states(book.orders.values()),
            "old_client_ids": list(self._old_client_ids),
            "auto_fills": dict(book.auto_fills),
            "ledger": self._ledger.to_state(),
            "orders_made": self._orders_made,
            "events_made": self._events_made,
        }

    @classmethod
    def from_state(
        cls,
        state: Mapping[str, Any],
        provider: MarketDataProvider,
        *,
        account_id: str | None = None,
        clock: Clock = utc_now,
        calendar: SessionCalendar | None = None,
        rules: ExchangeRules | None = None,
        finished: FinishedOrders | None = None,
        rates: Rates | None = None,
        abroad: Mapping[str, MarketAbroad] | None = None,
    ) -> PaperAccount:
        """Rebuild an account saved with :meth:`to_state`, in this or an earlier version.

        It starts HALTED and returns to its saved trading state only if the books agree.
        """
        if state.get("version") == 1:
            state = _from_version_1(state, provider, account_id or "paper")
        if state.get("version") not in (STATE_VERSION, CURRENCIES_VERSION, MARKETS_VERSION):
            raise ValueError(f"can't read paper account state version {state.get('version')!r}")
        if state["synthetic"] != provider.synthetic:
            raise ValueError("the saved account used a different kind of price data")
        if account_id is not None and account_id != state["account_id"]:
            raise ValueError("the saved state belongs to another account")
        account = cls(
            provider,
            Decimal(state["starting_cash"]),
            costs=state["costs"],
            slippage_bps=float(state["slippage_bps"]),
            account_id=state["account_id"],
            clock=clock,
            calendar=calendar,
            rules=rules,
            finished=finished,
            rates=rates,
            abroad=abroad,
            # So that loading reads no prices, and the kill switch works when they are down.
            session=date.fromisoformat(state["session"]),
        )
        account.restore(state)
        saved, reason = account._state, account._state_reason
        account._state, account._state_reason = "HALTED", "Starting up."
        differences = account.reconcile()
        account._state, account._state_reason = saved, reason
        if differences:
            more = f" (and {len(differences) - 1} more)" if len(differences) > 1 else ""
            account._halt(f"The books don't match: {differences[0]}{more}.", SYSTEM)
        return account

    def restore(self, state: Mapping[str, Any], pending: Iterable[DomainEvent] = ()) -> None:
        """Undo: put this account back to a state it had itself, and to the events it then held.

        To load a stored account use :meth:`from_state`, which also checks the books.
        """
        purses = {
            currency: _Purse(
                starting=Money(p["starting_cash"], currency),
                cash=Money(p["cash"], currency),
                realised=Money(p["realised"], currency),
                charges=Money(p["charges"], currency),
                rate=_rate_from(p),
            )
            for currency, p in {RUPEES: state, **state.get("purses", {})}.items()
        }
        book = _Book(
            purses=purses,
            session=date.fromisoformat(state["session"]),
            day_start_equity=Decimal(state["day_start_equity"]),
            peak_equity=Decimal(state["peak_equity"]),
            auto_fills=dict(state["auto_fills"]),
            went_ex=[
                _Ex(symbol, date.fromisoformat(day), Fraction(ratio))
                for symbol, day, ratio in state.get("went_ex", ())
            ],
            opened=None if state.get("opened") is None else date.fromisoformat(state["opened"]),
            abroad={c: date.fromisoformat(day) for c, day in state.get("abroad", {}).items()},
        )
        for symbol, p in state["positions"].items():
            book.positions[symbol] = _Position(
                cost=Money(p["cost"], p.get("currency", RUPEES)),
                quantity=p["quantity"],
                last_price=Decimal(p["last_price"]),
                bought_this_session=p["bought_this_session"],
                sector=p["sector"],
            )
        for saved in state["orders"]:
            order = self._finished.order(saved)
            if order.id in book.orders:
                raise ValueError(f"the saved state holds order {order.id} twice")
            book.orders[order.id] = order
        self._ledger = Ledger.from_state(state["ledger"])
        self._limits = RiskLimits.model_validate(state["limits"])
        self._book = book
        self._old_client_ids = dict.fromkeys(state.get("old_client_ids", ()))
        self._day, self._shut = book.session, None
        self._days_abroad = {code: (day, None) for code, day in book.abroad.items()}
        self._by_client_id = {
            o.client_order_id: o.id for o in book.orders.values() if o.client_order_id is not None
        }
        trading: TradingState = state["trading_state"]["state"]
        if trading not in ("ACTIVE", "REDUCING", "HALTED"):
            raise ValueError(f"unknown trading state {trading!r}")
        self._state, self._state_reason = trading, state["trading_state"]["reason"]
        self._fills_from = state.get("fills_from", "closes")
        began = state.get("reset_at")
        self._reset_at = None if began is None else datetime.fromisoformat(began)
        self._orders_made, self._events_made = state["orders_made"], state["events_made"]
        self._events = list(pending)


_OLD_STATES = {
    "OPEN": OrderState.ACCEPTED,
    "COMPLETE": OrderState.FILLED,
    "CANCELLED": OrderState.CANCELED,
    "REJECTED": OrderState.DENIED,
}


def _from_version_1(
    old: Mapping[str, Any], provider: MarketDataProvider, account_id: str
) -> dict[str, Any]:
    """Version 1 had no ledger, so its balances become the opening ones.

    If they don't balance, the account loads as HALTED, like any other whose books don't match.
    """
    sectors: dict[str, str] = {}
    with suppress(ToolError, OSError):
        sectors = {i.symbol: i.sector for i in provider.instruments()}
    marks = {s: p["last_price"] for s, p in old["positions"].items()}
    limits = RiskLimits.model_validate(old["limits"])
    opening = Balances(
        {
            "cash": Decimal(old["cash"]),
            "charges": Decimal(old["charges"]),
            "realised": -Decimal(old["realised"]),
            "capital": -Decimal(old["starting_cash"]),
            **{POSITION + s: Decimal(p["cost"]) for s, p in old["positions"].items()},
        },
        {s: p["quantity"] for s, p in old["positions"].items()},
    )
    ledger = Ledger(
        opening,
        {s: p["bought_this_session"] for s, p in old["positions"].items()},
        date.fromisoformat(old["session"]),
    )
    orders = []
    for order in old["orders"]:
        state = _OLD_STATES[order["status"]]
        last = marks.get(order["symbol"]) or order["price"] or order["trigger_price"] or "0.00"
        orders.append(
            {
                **order,
                "state": state.value,
                "strategy_id": None,
                "sector": sectors.get(order["symbol"], ""),
                "limits_version": limits.version,
                "last_price": last,
                "filled_quantity": order["quantity"] if state is OrderState.FILLED else 0,
                "last_fill": 0 if state is OrderState.FILLED else None,
                "reason_code": None,
            }
        )
    kill = old["kill_switch"]
    return {
        **{k: v for k, v in old.items() if k != "kill_switch"},
        "version": STATE_VERSION,
        "account_id": account_id,
        "peak_equity": str(max(Decimal(old["starting_cash"]), Decimal(old["day_start_equity"]))),
        "limits": limits.to_state(),
        "trading_state": {
            "state": "HALTED" if kill["engaged"] else "ACTIVE",
            "reason": kill["reason"] if kill["engaged"] else None,
        },
        "positions": {s: {**p, "sector": sectors.get(s, "")} for s, p in old["positions"].items()},
        "orders": orders,
        "auto_fills": {},
        "ledger": ledger.to_state(),
        "orders_made": len(orders),
        "events_made": 0,
    }


def _newest_session(provider: MarketDataProvider) -> date:
    """A new account's session. Without it a fresh install could not stop trading, or start."""
    try:
        return provider.last_session()
    except NoPrices:
        return _NO_SESSION


def _same_day_selling(symbol: str) -> bool:
    market = market_abroad(symbol)
    return market is not None and market.same_day_selling


def _rate_state(rate: KnownRate) -> dict[str, Any]:
    """Only what is known of it."""
    known = {
        "rate_as_of": None if rate.as_of is None else rate.as_of.isoformat(),
        "rate_source": rate.source,
        "rate_synthetic": rate.synthetic,
    }
    return {"rate": str(rate.value), **{k: v for k, v in known.items() if v is not None}}


def _rate_from(saved: Mapping[str, Any]) -> KnownRate:
    as_of = saved.get("rate_as_of")
    return KnownRate(
        value=Decimal(saved.get("rate", 1)),
        as_of=None if as_of is None else datetime.fromisoformat(as_of),
        source=saved.get("rate_source"),
        synthetic=saved.get("rate_synthetic"),
    )


def _ratio(action: ShareAction) -> Fraction:
    return Fraction(action.ratio).limit_denominator(1000)  # 1.3333333 means 4 for 3


def _decimal(value: Fraction) -> Decimal:
    return Decimal(value.numerator) / Decimal(value.denominator)


def _is_price(value: float) -> bool:
    return math.isfinite(value) and value > 0


def _rule(denial: Denial) -> Actor:
    """The limit that stopped trading, as the actor of the change."""
    return Actor(ActorKind.RULE, denial.code.value)


def _signed(operator: str | None, reason: str | None) -> tuple[str, str]:
    who, why = (operator or "").strip(), (reason or "").strip()
    if not who or not why:
        raise ToolError("This change needs the name of the person making it, and a reason.")
    return who, why


__all__ = [
    "CURRENCIES_VERSION",
    "MARKETS_VERSION",
    "STATE_VERSION",
    "AccountSnapshot",
    "AccountUse",
    "Actor",
    "ActorKind",
    "BalanceView",
    "Clock",
    "CompanyRules",
    "DayResult",
    "Difference",
    "DomainEvent",
    "IllegalTransition",
    "InstrumentRule",
    "KillSwitchView",
    "KnownRate",
    "MarketAbroad",
    "OrderChange",
    "OrderIdReused",
    "OrderPreview",
    "OrderRefused",
    "OrderTicket",
    "OrderView",
    "PaperAccount",
    "PositionView",
    "Rates",
    "ReasonCode",
    "RiskLimits",
    "TradingState",
    "utc_now",
]
