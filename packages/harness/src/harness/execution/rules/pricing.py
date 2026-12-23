"""What a market order pays on top of the last price."""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from harness.domain import Side
from harness.money import PAISE, to_tick


def market_price(last: Decimal, side: Side, slippage_bps: Decimal, tick: Decimal) -> Decimal:
    """``last`` with slippage, rounded to the next tick against the trader."""
    slippage = slippage_bps / 10_000
    if side == "BUY":
        return to_tick(last * (1 + slippage), tick, ROUND_CEILING)
    return max(to_tick(last * (1 - slippage), tick, ROUND_FLOOR), PAISE)


def impact(impact_bps: Decimal, shares: int, volume: int) -> Decimal:
    """Slippage in basis points that grows with the share of ``volume`` an order takes."""
    return impact_bps * shares / volume if volume else Decimal(0)


__all__ = ["impact", "market_price"]
