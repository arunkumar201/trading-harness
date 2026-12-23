"""The orders that move an account to its target weights."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from decimal import Decimal

from harness.construction.targets import TargetPortfolio
from harness.money import ZERO, exact
from harness.orders import OrderTicket
from harness.paper import AccountSnapshot

MIN_ORDER_VALUE = Decimal(1000)
CASH_BUFFER = Decimal("0.02")


def diff(
    targets: TargetPortfolio,
    snapshot: AccountSnapshot,
    prices: Mapping[str, float],
    *,
    min_order_value: Decimal = MIN_ORDER_VALUE,
    cash_buffer: Decimal = CASH_BUFFER,
) -> list[OrderTicket]:
    """Market orders that move the account to ``targets``, sells first, in whole shares.

    Orders still waiting count as done, so the same shares are not ordered twice.

    Buys are sized a little low (``cash_buffer``) to leave room for slippage and charges, and never
    above the account's limits for one order. A sale over them is sent in parts, so that a stock
    can always be sold out. A change worth less than ``min_order_value`` is left out, unless
    it sells the last of a stock. A holding that should be sold but has no price today still gets
    its ticket, so that the account records why it was not sold.
    """
    held = {p.symbol: p for p in snapshot.positions}
    waiting: Counter[tuple[str, str]] = Counter()
    for order in snapshot.orders:
        if order.status in ("OPEN", "PARTIAL"):
            waiting[order.symbol, order.side] += order.quantity - order.filled_quantity
    investable = exact(snapshot.equity) * (1 - cash_buffer)
    cap = exact(snapshot.limits.max_order_value) * (1 - cash_buffer)
    sells: list[OrderTicket] = []
    buys: list[OrderTicket] = []
    for symbol in sorted(set(held) | set(targets.weights)):
        have = held[symbol].quantity if symbol in held else 0
        weight = targets.weights.get(symbol, ZERO)
        quote = prices.get(symbol)
        if quote is None or not math.isfinite(quote) or quote <= 0:
            if have and not weight and held[symbol].sellable_quantity:
                quantity = held[symbol].sellable_quantity
                sells.append(OrderTicket(symbol=symbol, side="SELL", quantity=quantity))
            continue
        price = exact(quote)
        part = min(math.floor(cap / price), snapshot.limits.max_quantity)
        want = math.floor(investable * weight / price)
        have_after = have - waiting[symbol, "SELL"]
        if want < have_after:
            if want and (have_after - want) * price < min_order_value:
                continue
            quantity = min(have_after - want, held[symbol].sellable_quantity)
            part = max(part, 1)
            while quantity > 0:
                sells.append(OrderTicket(symbol=symbol, side="SELL", quantity=min(part, quantity)))
                quantity -= part
        else:
            missing = want - have_after - waiting[symbol, "BUY"]
            if missing * price < min_order_value:
                continue
            quantity = min(missing, part)
            if quantity > 0:
                buys.append(OrderTicket(symbol=symbol, side="BUY", quantity=quantity))
    return sells + buys


__all__ = ["CASH_BUFFER", "MIN_ORDER_VALUE", "diff"]
