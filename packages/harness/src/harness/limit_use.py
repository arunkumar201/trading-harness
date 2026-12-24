"""How much of each risk limit an account uses, for a person to look at.

This only reports. The checks that refuse an order are in :mod:`harness.risk`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import ROUND_DOWN, Decimal
from typing import Literal

from pydantic import BaseModel, Field

from harness.domain import company_of
from harness.money import ZERO, Rupees, exact
from harness.risk import RiskLimits, TradingState


class LimitUse(BaseModel):
    """One limit. ``used`` is null for a limit on each order, which has no use between orders."""

    name: str = Field(description="The field of RiskLimits, such as max_daily_loss.")
    unit: Literal["inr", "percent", "count"]
    limit: Rupees
    used: Rupees | None = None
    used_pct: float | None = Field(
        default=None, description="Percent of the limit. Rounded down, so 100 means it is reached."
    )
    subject: str | None = Field(
        default=None, description="The stock, sector or strategy that uses the most."
    )


class RiskView(BaseModel):
    limits_version: int
    limits: list[LimitUse]
    exceptions: list[str] = Field(description="Stocks with rules of their own.")
    trading_state: TradingState
    trading_state_reason: str | None
    synthetic: bool
    as_of: date


def limit_uses(
    limits: RiskLimits,
    *,
    equity: Decimal,
    day_start_equity: Decimal,
    peak_equity: Decimal,
    exposure: Mapping[str, Decimal],
    sectors: Mapping[str, str],
    auto_fills: Mapping[str, int],
) -> list[LimitUse]:
    """Every limit. ``exposure`` is holdings plus waiting buys in rupees, by stock."""
    by_sector: dict[str, Decimal] = {}
    for symbol, value in exposure.items():
        sector = sectors[symbol] or "No known sector"
        by_sector[sector] = by_sector.get(sector, ZERO) + value

    # Both listings of a company are one stock here, as in the check before an order.
    by_company: dict[str, Decimal] = {}
    for symbol, value in exposure.items():
        company = company_of(symbol)
        by_company[company] = by_company.get(company, ZERO) + value

    def of_equity(value: Decimal) -> Decimal:
        return value / equity * 100 if equity > 0 else ZERO

    top_company, in_stock = _largest(by_company)
    # Named by its listing when only one is held.
    held = [symbol for symbol in exposure if company_of(symbol) == top_company]
    top_stock = held[0] if len(held) == 1 else top_company
    top_sector, in_sector = _largest(by_sector)
    strategy, fills = _largest({name: Decimal(n) for name, n in auto_fills.items()})
    fall = max(peak_equity - equity, ZERO)
    return [
        _used("max_daily_loss", "inr", limits.max_daily_loss, max(day_start_equity - equity, ZERO)),
        _used(
            "max_drawdown_pct",
            "percent",
            exact(limits.max_drawdown_pct),
            fall / peak_equity * 100 if peak_equity > 0 else ZERO,
        ),
        _used(
            "max_position_pct",
            "percent",
            exact(limits.max_position_pct),
            of_equity(in_stock),
            top_stock,
        ),
        _used(
            "max_sector_pct",
            "percent",
            exact(limits.max_sector_pct),
            of_equity(in_sector),
            top_sector,
        ),
        _used(
            "max_gross_exposure_pct",
            "percent",
            exact(limits.max_gross_exposure_pct),
            of_equity(sum(exposure.values(), ZERO)),
        ),
        _used(
            "max_open_positions",
            "count",
            Decimal(limits.max_open_positions),
            Decimal(len(exposure)),
        ),
        _used(
            "max_auto_fills_per_strategy",
            "count",
            Decimal(limits.max_auto_fills_per_strategy),
            fills,
            strategy,
        ),
        LimitUse(name="max_order_value", unit="inr", limit=limits.max_order_value),
        LimitUse(name="max_quantity", unit="count", limit=Decimal(limits.max_quantity)),
        LimitUse(name="price_collar_pct", unit="percent", limit=exact(limits.price_collar_pct)),
        LimitUse(name="circuit_band_pct", unit="percent", limit=exact(limits.circuit_band_pct)),
        LimitUse(name="tick_size", unit="inr", limit=limits.tick_size),
        LimitUse(
            name="max_orders_per_second",
            unit="count",
            limit=Decimal(limits.max_orders_per_second),
        ),
        LimitUse(
            name="max_price_age_sessions",
            unit="count",
            limit=Decimal(limits.max_price_age_sessions),
        ),
    ]


def _largest(amounts: Mapping[str, Decimal]) -> tuple[str | None, Decimal]:
    if not amounts:
        return None, ZERO
    name = max(sorted(amounts), key=lambda key: amounts[key])
    return name, amounts[name]


def _used(
    name: str,
    unit: Literal["inr", "percent", "count"],
    limit: Decimal,
    used: Decimal,
    subject: str | None = None,
) -> LimitUse:
    """Rounded down, so that neither figure says the limit is reached before it is."""
    return LimitUse(
        name=name,
        unit=unit,
        limit=limit,
        used=used if unit == "count" else used.quantize(Decimal("0.01"), rounding=ROUND_DOWN),
        used_pct=float((used / limit * 100).quantize(Decimal("0.1"), rounding=ROUND_DOWN)),
        subject=subject,
    )


__all__ = ["LimitUse", "RiskView", "limit_uses"]
