"""What the exchange has set for a day, as the paper account asks for it.

The account works without it: it then uses only its own limits and one fixed set of charges.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

from harness.domain import InstrumentId
from harness.markets import market_abroad
from harness.ports import ChargeSchedule, TradingCalendar
from harness.risk import InstrumentRule, RiskLimits


class ExchangeRules(Protocol):
    @property
    def calendar(self) -> TradingCalendar: ...

    @property
    def charges(self) -> ChargeSchedule:
        """Asked once for each fill. A sale's ``dp`` is what the first sale of a day pays."""
        ...

    def instrument(self, symbol: str) -> InstrumentId: ...

    def shut(self, day: date) -> str | None:
        """Why no order can be placed on ``day``, as a sentence. None when there is a session."""
        ...

    def rule(self, symbol: str, day: date) -> InstrumentRule | None:
        """Tick, lot and price band of a stock on ``day``. None if it wasn't listed then.

        What isn't known is left out of the rule, and the account's own limit then counts alone.
        """
        ...


def with_rule(limits: RiskLimits, symbol: str, rule: InstrumentRule) -> RiskLimits:
    """``limits`` with the exchange's ``rule`` for one stock.

    The exchange decides the tick and the lot. The narrower of the two price bands counts, so its
    list can never loosen a limit that a person set. In a market without a daily band only the one
    that a person set for this very stock counts.
    """
    own, market = limits.rule(symbol), market_abroad(symbol)
    band = float(limits.band(symbol) * 100)
    if market is not None and not market.daily_band:
        band = own.circuit_band_pct or 100
    merged = InstrumentRule(
        tradable=own.tradable and rule.tradable,
        tick_size=rule.tick_size or own.tick_size,
        lot_size=max(own.lot_size, rule.lot_size),
        circuit_band_pct=min(band, rule.circuit_band_pct or band),
    )
    return limits.model_copy(
        update={"instrument_rules": {**limits.instrument_rules, symbol: merged}}
    )


__all__ = ["ExchangeRules", "with_rule"]
