"""The checks every order passes, in deterministic code.

A missing or unreadable input, or a check that fails to run, means the order is denied.

The account gathers the facts into a :class:`RiskContext`; the checks here only read it. That keeps
one list of rules for placing an order, for previewing one, and for a waiting order about to fill.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

from harness.domain import RUPEES, company_of
from harness.money import PAISE, Rupees, WholePaise, amount_text, exact, inr, money
from harness.orders import Side
from harness.risk.state import TradingState, allows

log = logging.getLogger(__name__)


class ReasonCode(StrEnum):
    """Why an order was denied or cancelled. The names are stable; the sentences may change."""

    INPUT_MISSING = "INPUT_MISSING"
    TRADING_HALTED = "TRADING_HALTED"
    TRADING_REDUCING = "TRADING_REDUCING"
    SIMULATED_PRICE = "SIMULATED_PRICE"
    NOT_TRADABLE = "NOT_TRADABLE"
    PRICE_STALE = "PRICE_STALE"
    TICK_SIZE = "TICK_SIZE"
    LOT_SIZE = "LOT_SIZE"
    CIRCUIT_BAND = "CIRCUIT_BAND"
    TRIGGER_PASSED = "TRIGGER_PASSED"
    MAX_QUANTITY = "MAX_QUANTITY"
    MAX_ORDER_VALUE = "MAX_ORDER_VALUE"
    PRICE_COLLAR = "PRICE_COLLAR"
    DAILY_LOSS = "DAILY_LOSS"
    DRAWDOWN = "DRAWDOWN"
    ORDER_RATE = "ORDER_RATE"
    STRATEGY_PAUSED = "STRATEGY_PAUSED"
    NO_POSITION = "NO_POSITION"
    NOT_SELLABLE = "NOT_SELLABLE"
    INSUFFICIENT_CASH = "INSUFFICIENT_CASH"
    MAX_POSITIONS = "MAX_POSITIONS"
    MAX_POSITION = "MAX_POSITION"
    MAX_SECTOR = "MAX_SECTOR"
    MAX_GROSS = "MAX_GROSS"
    COMPANY_EXPOSURE = "COMPANY_EXPOSURE"
    COMPANY_DAILY_LOSS = "COMPANY_DAILY_LOSS"
    CANCELED_BY_USER = "CANCELED_BY_USER"
    CORPORATE_ACTION = "CORPORATE_ACTION"
    NOT_SENT = "NOT_SENT"
    NO_SESSION = "NO_SESSION"
    NO_EXCHANGE_RATE = "NO_EXCHANGE_RATE"
    ACCOUNT_RESET = "ACCOUNT_RESET"


def _whole_paise(tick: Decimal) -> Decimal:
    if tick % PAISE:
        raise ValueError("a tick must be a whole number of paise")
    return money(tick)


class InstrumentRule(BaseModel):
    """What differs from the defaults for one stock."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    tradable: bool = True
    tick_size: Rupees | None = Field(default=None, ge=PAISE, max_digits=24)
    lot_size: int = Field(default=1, ge=1)
    circuit_band_pct: float | None = Field(default=None, gt=0, le=100)

    @field_validator("tick_size")
    @classmethod
    def _tick(cls, tick: Decimal | None) -> Decimal | None:
        return None if tick is None else _whole_paise(tick)


class RiskLimits(BaseModel):
    """Checked before every order. The defaults suit an account of 10 lakh rupees.

    Amounts are in rupees, and count what an account has in other currencies too.
    """

    # Defaults are validated so that a number has one spelling, 5.0, before and after a save.
    model_config = ConfigDict(
        extra="forbid", frozen=True, allow_inf_nan=False, validate_default=True
    )

    version: int = Field(default=1, ge=1, description="Goes up by one with every change.")
    max_order_value: WholePaise = Field(
        default=Decimal(200_000), gt=0, description="INR in one order."
    )
    max_quantity: int = Field(default=100_000, ge=1, description="Shares in one order.")
    max_position_pct: float = Field(
        default=25, gt=0, le=100, description="Largest share of equity in one stock, in percent."
    )
    max_sector_pct: float = Field(
        default=50, gt=0, le=100, description="Largest share of equity in one sector, in percent."
    )
    max_gross_exposure_pct: float = Field(
        default=100, gt=0, le=100, description="Holdings and waiting buys over equity, in percent."
    )
    max_open_positions: int = Field(default=10, ge=1, description="Stocks held at once.")
    max_daily_loss: WholePaise = Field(
        default=Decimal(30_000), gt=0, description="INR lost in one session before trading stops."
    )
    max_drawdown_pct: float = Field(
        default=20, gt=0, le=100, description="Fall from peak equity, in percent, that stops it."
    )
    price_collar_pct: float = Field(
        default=10, gt=0, le=100, description="Furthest a limit price may be from its reference."
    )
    circuit_band_pct: float = Field(
        default=20, gt=0, le=100, description="Daily price band around the last close, in percent."
    )
    tick_size: Rupees = Field(
        default=Decimal("0.05"), ge=PAISE, max_digits=24, description="Smallest price step, in INR."
    )
    max_price_age_sessions: int = Field(
        default=1, ge=0, description="Sessions the newest price may be behind the clock."
    )
    max_orders_per_second: int = Field(
        default=5, ge=1, le=9, description="New orders in any second. Cancels are never limited."
    )
    max_auto_fills_per_strategy: int = Field(
        default=20, ge=1, description="Automatic fills before a person must resume a strategy."
    )
    instrument_rules: dict[str, InstrumentRule] = Field(
        default_factory=dict, description="Exceptions for single stocks, by symbol."
    )

    @field_validator("tick_size")
    @classmethod
    def _tick(cls, tick: Decimal) -> Decimal:
        return _whole_paise(tick)

    @field_validator("instrument_rules")
    @classmethod
    def _upper(cls, rules: dict[str, InstrumentRule]) -> dict[str, InstrumentRule]:
        return {symbol.strip().upper(): rule for symbol, rule in rules.items()}

    def rule(self, symbol: str) -> InstrumentRule:
        """A BSE listing without a rule of its own follows its company's, and one that is switched
        off is off on both exchanges."""
        company = self.instrument_rules.get(company_of(symbol))
        own = self.instrument_rules.get(symbol) or company or _NO_RULE
        if company is not None and not company.tradable:
            return own.model_copy(update={"tradable": False})
        return own

    def tick(self, symbol: str) -> Decimal:
        return self.rule(symbol).tick_size or self.tick_size

    def band(self, symbol: str) -> Decimal:
        """The daily price band as a fraction."""
        return exact(self.rule(symbol).circuit_band_pct or self.circuit_band_pct) / 100

    def to_state(self) -> dict[str, Any]:
        """Plain JSON with every decimal number as a string."""
        return {k: _strings(v) for k, v in self.model_dump().items()}


_NO_RULE = InstrumentRule()


def _strings(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strings(v) for k, v in value.items()}
    return str(exact(value)) if isinstance(value, float | Decimal) else value


@dataclass(frozen=True, slots=True)
class Denial:
    code: ReasonCode
    reason: str
    limit: Decimal | int | None = None
    """The number that may not be passed. None where the check isn't about a number."""
    actual: Decimal | int | str | None = None
    """What the order would have made it, or what was found instead."""
    limits_version: int | None = None
    """Set by :func:`decide`."""

    def to_state(self) -> dict[str, Any]:
        """Plain JSON with every number as a string. The sentence is on the order."""
        return {
            "code": self.code.value,
            "limit": None if self.limit is None else str(self.limit),
            "actual": None if self.actual is None else str(self.actual),
            "limits_version": self.limits_version,
        }


@dataclass(frozen=True, slots=True)
class CompanyTotals:
    """What the other accounts of a company use together, and the most that all of them may."""

    at_stake: Decimal
    """Holdings and waiting buys in rupees."""
    day: date | None
    """The newest session that any of them is in."""
    loss: Decimal
    """In that session. Below 0 on a day in profit."""
    max_at_stake: Decimal
    max_loss: Decimal


@dataclass(frozen=True, slots=True)
class RiskContext:
    """Everything the checks look at. ``value`` and exposures are the most the order could use.

    Prices, ``value``, ``charges`` and ``free_cash`` are in ``currency``. Everything else is in
    rupees, as the limits are.
    """

    limits: RiskLimits
    trading_state: TradingState
    trading_state_reason: str | None
    symbol: str
    side: Side
    quantity: int
    price: Decimal | None
    trigger_price: Decimal | None
    value: Decimal
    charges: Decimal
    # market
    last: Decimal | None
    """Close in the newest session, or None if the stock didn't trade then."""
    session: date
    listed: bool
    simulated_ok: bool
    fresh: bool
    # account
    equity: Decimal
    day_start_equity: Decimal
    peak_equity: Decimal
    free_cash: Decimal
    held: int
    sellable: int
    bought_this_session: int
    sector: str
    symbol_exposure: Decimal
    """Holdings plus waiting buys in this stock, without this order."""
    sector_exposure: Decimal
    gross_exposure: Decimal
    recent_orders: int
    strategy_id: str | None = None
    strategy_fills: int = 0
    names: frozenset[str] = field(default_factory=frozenset)
    exchange_denial: Denial | None = None
    """Set when the exchange takes no order: it is shut that day, or doesn't list the stock."""
    company: CompanyTotals | None = None
    """Set where the company has several accounts."""
    currency: str = RUPEES
    rate: Decimal | None = None
    """Rupees for one unit of ``currency``, or None if that isn't known. Not used for rupees."""
    loss_session: date | None = None
    """The session of the account that a day's loss is of. ``session`` is that of the stock's
    market, and the same when this is None."""

    @property
    def rupees(self) -> Decimal:
        """``value`` as the limits count it."""
        if self.currency == RUPEES:
            return self.value
        if self.rate is None:
            raise ValueError(f"no exchange rate for {self.currency}")
        return money(self.value * self.rate)


Check = Callable[[RiskContext], Denial | None]


def _inputs(c: RiskContext) -> Denial | None:
    """A NaN, an infinity or a negative amount would get past a comparison with a limit."""

    def number(x: object) -> bool:
        return isinstance(x, Decimal) and x.is_finite()

    ok: dict[str, bool] = {}
    ok["trading_state"] = c.trading_state in get_args(TradingState)
    ok["side"] = c.side in get_args(Side)
    ok["symbol"] = isinstance(c.symbol, str) and bool(c.symbol)
    ok["session"] = isinstance(c.session, date)
    ok["names"] = isinstance(c.names, frozenset)
    ok["currency"] = isinstance(c.currency, str) and bool(c.currency)
    ok["rate"] = c.rate is None or (number(c.rate) and c.rate > 0)
    for name in ("listed", "simulated_ok", "fresh"):
        ok[name] = type(getattr(c, name)) is bool
    for name in ("equity", "free_cash"):
        ok[name] = number(getattr(c, name))
    for name in (
        *("charges", "day_start_equity", "peak_equity"),
        *("symbol_exposure", "sector_exposure", "gross_exposure"),
    ):
        ok[name] = number(getattr(c, name)) and getattr(c, name) >= 0
    # With no price the value is 0, and the instrument check says why.
    ok["value"] = number(c.value) and (c.value > 0 or (c.value == 0 and c.last is None))
    for name in ("price", "trigger_price", "last"):
        x = getattr(c, name)
        ok[name] = x is None or (number(x) and x > 0)
    ok["quantity"] = type(c.quantity) is int and c.quantity > 0
    ok["sellable"] = type(c.sellable) is int
    for name in ("held", "bought_this_session", "recent_orders", "strategy_fills"):
        ok[name] = type(getattr(c, name)) is int and getattr(c, name) >= 0
    if (all_of := c.company) is not None:
        amounts = (all_of.at_stake, all_of.loss, all_of.max_at_stake, all_of.max_loss)
        ok["company"] = all(map(number, amounts)) and all_of.at_stake >= 0
    if all(ok.values()):
        return None
    bad = ", ".join(name for name, good in ok.items() if not good)
    return Denial(ReasonCode.INPUT_MISSING, f"The order can't be checked: bad {bad}.")


def _state(c: RiskContext) -> Denial | None:
    if allows(c.trading_state, c.side, c.quantity, c.sellable):
        return None
    if c.trading_state == "REDUCING":
        # For a sell of more than is free, the check of the shares says why.
        return _shares(c) or Denial(
            ReasonCode.TRADING_REDUCING,
            f"Only sells are allowed now: {c.trading_state_reason}",
            actual=c.trading_state,
        )
    return Denial(
        ReasonCode.TRADING_HALTED,
        f"Paper trading is stopped: {c.trading_state_reason}",
        actual=c.trading_state,
    )


def _exchange(c: RiskContext) -> Denial | None:
    return c.exchange_denial


def _exchange_rate(c: RiskContext) -> Denial | None:
    if c.currency == RUPEES or c.rate is not None:
        return None
    return Denial(
        ReasonCode.NO_EXCHANGE_RATE,
        f"There is no exchange rate for {c.currency} now, and without one an order for {c.symbol} "
        "can't be checked against the limits, which are in rupees.",
    )


def _buy_exchange_rate(c: RiskContext) -> Denial | None:
    """A waiting sell is checked against nothing in rupees."""
    return None if c.side == "SELL" else _exchange_rate(c)


def _tradable(c: RiskContext) -> Denial | None:
    if c.limits.rule(c.symbol).tradable:
        return None
    return Denial(ReasonCode.NOT_TRADABLE, f"Trading in {c.symbol} is switched off.")


def _instrument(c: RiskContext) -> Denial | None:
    if not c.simulated_ok:
        return Denial(
            ReasonCode.SIMULATED_PRICE, "The prices are of a different kind than this account's."
        )
    if denial := _tradable(c):
        return denial
    if c.last is None or not c.listed:
        return Denial(
            ReasonCode.NOT_TRADABLE,
            f"{c.symbol} has no price for {c.session}, so it can't be traded.",
        )
    if not c.fresh:
        return Denial(
            ReasonCode.PRICE_STALE, f"The newest prices are from {c.session}, which is too old."
        )
    return None


def _edge(middle: Decimal, share: Decimal, price: Decimal) -> Decimal:
    """The end of the allowed range on the side where ``price`` is."""
    return middle * (1 + share if price > middle else 1 - share)


def _price_steps(c: RiskContext) -> Denial | None:
    lot = c.limits.rule(c.symbol).lot_size
    if c.quantity % lot:
        return Denial(
            ReasonCode.LOT_SIZE, f"{c.symbol} trades in lots of {lot} shares.", lot, c.quantity
        )
    tick, band, last = c.limits.tick(c.symbol), c.limits.band(c.symbol), c.last or Decimal(0)
    tick_text = amount_text(tick, c.currency)
    for name, price in (("price", c.price), ("trigger price", c.trigger_price)):
        if price is None:
            continue
        if price % tick:
            return Denial(
                ReasonCode.TICK_SIZE, f"The {name} must be a multiple of {tick_text}.", tick, price
            )
        if abs(price - last) > last * band:
            return Denial(
                ReasonCode.CIRCUIT_BAND,
                f"The {name} is outside the {band * 100:g}% daily band around {last}.",
                _edge(last, band, price),
                price,
            )
    if c.trigger_price is not None:
        passed = last >= c.trigger_price if c.side == "BUY" else last <= c.trigger_price
        if passed:
            word = "above" if c.side == "BUY" else "below"
            return Denial(
                ReasonCode.TRIGGER_PASSED,
                f"The trigger price must be {word} the last price of {last}.",
                last,
                c.trigger_price,
            )
    return None


def _size(c: RiskContext) -> Denial | None:
    limits = c.limits
    if c.quantity > limits.max_quantity:
        return Denial(
            ReasonCode.MAX_QUANTITY,
            f"{c.quantity:,} shares is over the {limits.max_quantity:,} limit for one order.",
            limits.max_quantity,
            c.quantity,
        )
    if c.rupees > limits.max_order_value:
        return Denial(
            ReasonCode.MAX_ORDER_VALUE,
            f"The order is worth about {inr(c.rupees)}, over the {inr(limits.max_order_value)} "
            "limit for one order.",
            exact(limits.max_order_value),
            c.rupees,
        )
    return None


def _buy_size(c: RiskContext) -> Denial | None:
    """A limit on size must not hold back a waiting sell, which only reduces risk."""
    return None if c.side == "SELL" else _size(c)


def _collar(c: RiskContext) -> Denial | None:
    """A stop order's limit is measured from its trigger, since that is when it goes live."""
    reference = c.trigger_price or c.last
    if c.price is None or reference is None:
        return None
    collar = exact(c.limits.price_collar_pct) / 100
    if abs(c.price - reference) > reference * collar:
        return Denial(
            ReasonCode.PRICE_COLLAR,
            f"The price is more than {c.limits.price_collar_pct:g}% from {reference}.",
            _edge(reference, collar, c.price),
            c.price,
        )
    return None


def loss_denial(
    limits: RiskLimits, equity: Decimal, day_start: Decimal, peak: Decimal, session: date
) -> Denial | None:
    """Set when the day's loss or the fall from the peak has reached its limit."""
    loss, limit = day_start - equity, limits.max_daily_loss
    if loss >= limit:
        return Denial(
            ReasonCode.DAILY_LOSS,
            f"The account lost {inr(loss)} in the session of {session}, "
            f"at or over the {inr(limit)} limit.",
            limit,
            loss,
        )
    fall, most = peak - equity, peak * exact(limits.max_drawdown_pct) / 100
    if fall >= most:
        return Denial(
            ReasonCode.DRAWDOWN,
            f"The account is {inr(fall)} below its peak of {inr(peak)}, "
            f"at or over the {limits.max_drawdown_pct:g}% limit.",
            most,
            fall,
        )
    return None


def _loss(c: RiskContext) -> Denial | None:
    # In REDUCING a person has already stepped in, and must be able to sell.
    if c.trading_state != "ACTIVE":
        return None
    day = c.loss_session or c.session
    return loss_denial(c.limits, c.equity, c.day_start_equity, c.peak_equity, day)


def _rate(c: RiskContext) -> Denial | None:
    if c.recent_orders < c.limits.max_orders_per_second:
        return None
    return Denial(
        ReasonCode.ORDER_RATE,
        f"More than {c.limits.max_orders_per_second} orders in one second. Wait a moment.",
        c.limits.max_orders_per_second,
        c.recent_orders + 1,
    )


def strategy_denial(c: RiskContext) -> Denial | None:
    if c.strategy_id is None or c.strategy_fills < c.limits.max_auto_fills_per_strategy:
        return None
    return Denial(
        ReasonCode.STRATEGY_PAUSED,
        f"Strategy {c.strategy_id} has had {c.strategy_fills} automatic fills. "
        "A person must resume it.",
        c.limits.max_auto_fills_per_strategy,
        c.strategy_fills + 1,
    )


def _shares(c: RiskContext) -> Denial | None:
    if c.side == "BUY":
        return None
    if c.held == 0:
        return Denial(ReasonCode.NO_POSITION, f"You don't hold any {c.symbol}.", c.held, c.quantity)
    if c.quantity <= c.sellable:
        return None
    why = ""
    if c.bought_this_session:
        why = f" {c.bought_this_session} bought this session settle next session."
    return Denial(
        ReasonCode.NOT_SELLABLE,
        f"You can sell {c.sellable} of your {c.held} {c.symbol} shares now.{why}",
        c.sellable,
        c.quantity,
    )


def buy_denial(c: RiskContext) -> Denial | None:
    """Cash and exposure. Also run when a waiting buy is about to fill."""
    if c.side == "SELL":
        return None
    limits, needed = c.limits, c.value + c.charges
    if needed > c.free_cash:
        return Denial(
            ReasonCode.INSUFFICIENT_CASH,
            f"This needs {amount_text(needed, c.currency)} with charges, and "
            f"{amount_text(c.free_cash, c.currency)} is available.",
            c.free_cash,
            needed,
        )
    if c.symbol not in c.names and len(c.names) >= limits.max_open_positions:
        return Denial(
            ReasonCode.MAX_POSITIONS,
            f"You already have {len(c.names)} stocks, which is the limit.",
            limits.max_open_positions,
            len(c.names) + 1,
        )
    sector = c.sector or "Stocks with no known sector"
    for code, what, before, limit, one in (
        (
            ReasonCode.MAX_POSITION,
            c.symbol,
            c.symbol_exposure,
            limits.max_position_pct,
            "one stock",
        ),
        (ReasonCode.MAX_SECTOR, sector, c.sector_exposure, limits.max_sector_pct, "one sector"),
        (
            ReasonCode.MAX_GROSS,
            "All holdings",
            c.gross_exposure,
            limits.max_gross_exposure_pct,
            "everything together",
        ),
    ):
        total = before + c.rupees
        if total * 100 > c.equity * exact(limit):
            share = f"{total / c.equity * 100:.1f}%" if c.equity > 0 else "all"
            return Denial(
                code,
                f"{what} would be {share} of the account, over the {limit:g}% limit for {one}.",
                c.equity * exact(limit) / 100,
                total,
            )
    return None


def _company(c: RiskContext) -> Denial | None:
    """What all accounts of the company hold and lost together. A sell only makes it less.

    A trader reads the reason, so it doesn't say how much the others have.
    """
    if c.side == "SELL" or (others := c.company) is None:
        return None
    if others.at_stake + c.gross_exposure + c.rupees > others.max_at_stake:
        return Denial(
            ReasonCode.COMPANY_EXPOSURE,
            "This would take the accounts of your company together over the "
            f"{inr(others.max_at_stake)} limit for all of them.",
            others.max_at_stake,
        )
    if others.loss + c.day_start_equity - c.equity >= others.max_loss:
        return Denial(
            ReasonCode.COMPANY_DAILY_LOSS,
            f"The accounts of your company together lost {inr(others.max_loss)} or more in the "
            "session, which is the limit for all of them.",
            others.max_loss,
        )
    return None


CHECKS: tuple[Check, ...] = (
    _state,
    _exchange,
    _exchange_rate,
    _instrument,
    _price_steps,
    _size,
    _collar,
    _loss,
    _rate,
    strategy_denial,
    _shares,
    buy_denial,
    _company,
)


FILL_CHECKS: tuple[Check, ...] = (
    _exchange,
    _buy_exchange_rate,
    _tradable,
    _buy_size,
    strategy_denial,
    buy_denial,
    _company,
)
"""Run again when a waiting order is about to fill: limits and prices may have moved."""


def decide(context: RiskContext, checks: tuple[Check, ...] = CHECKS) -> Denial | None:
    """The first check that fails, or None if the order may go ahead. Never raises."""
    try:
        denial = next((found for check in (_inputs, *checks) if (found := check(context))), None)
    except Exception:
        log.exception("risk_check_failed")
        denial = Denial(ReasonCode.INPUT_MISSING, "The order can't be checked: a check failed.")
    if denial is None:
        return None
    version = getattr(getattr(context, "limits", None), "version", None)
    return replace(denial, limits_version=version)


__all__ = [
    "CHECKS",
    "FILL_CHECKS",
    "CompanyTotals",
    "Denial",
    "InstrumentRule",
    "ReasonCode",
    "RiskContext",
    "RiskLimits",
    "TradingState",
    "decide",
]
