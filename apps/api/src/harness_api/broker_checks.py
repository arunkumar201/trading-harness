"""What an order at a person's own broker may be: each check says no with :class:`Refused`.

They work on what the broker said a moment ago and on our own rows, and send nothing themselves.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from harness.brokers import Portfolio
from harness.brokers.trading import BrokerOrder, LiveOrder
from harness.orders import Side
from harness.paper import TradingState
from harness.risk import RiskLimits

from harness_api.db import BrokerOrderRow
from harness_api.errors import ErrorCode
from harness_api.http import ApiError

CURRENCY = {"NSE": "INR", "BSE": "INR", "US": "USD"}


class Refused(ApiError):
    """A check said no. ``check`` names it for the audit log, which others in the organisation
    read: the message may hold what the person owns."""

    def __init__(
        self, check: str, message: str, status: int = 409, code: ErrorCode = "conflict"
    ) -> None:
        super().__init__(status, code, message, {"Retry-After": "1"} if status == 429 else None)
        self.check = check


@dataclass(frozen=True, slots=True)
class Account:
    """What the broker said just now."""

    token: str
    asked_at: datetime
    orders: list[BrokerOrder]
    portfolio: Portfolio


def check_state(state: TradingState, side: Side) -> None:
    if state == "HALTED" or (state != "ACTIVE" and side != "SELL"):
        only = " Only sells may go out." if state == "REDUCING" else ""
        raise Refused("trading_state", f"Trading is stopped in your organisation.{only}")


def check_size(order: LiveOrder, limits: RiskLimits, max_usd: Decimal) -> None:
    if order.quantity > limits.max_quantity:
        raise Refused("max_quantity", f"One order may have at most {limits.max_quantity} shares.")
    currency = CURRENCY[order.exchange]
    most = limits.max_order_value if currency == "INR" else max_usd
    if order.quantity * order.price > most:
        raise Refused("max_order_value", f"One order may be worth at most {currency} {most:,.2f}.")


def _left(order: BrokerOrder) -> int:
    """How much of it can still fill."""
    return order.quantity - order.filled_quantity if order.status in ("open", "unknown") else 0


def check_holdings(order: LiveOrder, account: Account, unseen: Sequence[BrokerOrderRow]) -> None:
    """Never more than is held, so that nothing is sold short. A share is the same one on NSE and
    BSE, and some brokers don't say which. What was bought today doesn't count until the broker
    lists it as held, and what was sold today is taken off."""
    currency, folio = CURRENCY[order.exchange], account.portfolio

    def ours(symbol: str, of: str, kind: str) -> bool:
        return (symbol, of) == (order.symbol, currency) and kind != "currency_future"

    held = sum(
        (h.quantity for h in folio.holdings if ours(h.symbol, h.currency, h.asset_type)), Decimal(0)
    )
    held += sum(
        min(p.quantity, Decimal(0))
        for p in folio.positions
        if ours(p.symbol, p.currency, p.asset_type)
    )
    selling = sum(_left(o) for o in account.orders if (o.symbol, o.side) == (order.symbol, "SELL"))
    selling += sum(r.quantity for r in unseen if (r.symbol, r.side) == (order.symbol, "SELL"))
    if order.quantity > held - selling:
        free = max(0, int(held - selling))
        raise Refused(
            "holdings", f"You can sell at most {free} {order.symbol} there now. No short selling."
        )


def check_cash(order: LiveOrder, account: Account, unseen: Sequence[BrokerOrderRow]) -> None:
    """Charges come on top, and the broker takes those into account itself."""
    currency = CURRENCY[order.exchange]
    cash = [c.amount for c in account.portfolio.cash if c.currency == currency]
    if not cash:
        raise Refused("cash", f"This broker reports no {currency} cash, so nothing can be bought.")
    free = sum(cash) - sum(
        r.quantity * r.price for r in unseen if (r.side, r.currency) == ("BUY", currency)
    )
    if currency == "USD":
        # Indian brokers take waiting buys off the cash they report. Alpaca doesn't, and would lend
        # the rest.
        for other in account.orders:
            if other.side == "BUY" and (left := _left(other)):
                if other.price is None:
                    raise Refused("cash", "A buy without a price waits there. Cancel it first.")
                free -= left * other.price
    if order.quantity * order.price > free:
        raise Refused("cash", f"There is only {currency} {max(free, Decimal(0)):,.2f} free there.")


def by_ids(
    orders: Iterable[BrokerOrder],
) -> tuple[dict[str | None, BrokerOrder], dict[str | None, BrokerOrder]]:
    """By the broker's id and by ours. Neither has a None."""
    by_id: dict[str | None, BrokerOrder] = {}
    by_ours: dict[str | None, BrokerOrder] = {}
    for order in orders:
        by_id[order.order_id] = order
        if order.client_order_id:
            by_ours[order.client_order_id] = order
    return by_id, by_ours
