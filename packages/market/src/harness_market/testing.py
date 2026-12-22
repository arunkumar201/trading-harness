"""Checks every ``HistorySource`` must pass. Run them in the tests of each new provider."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from harness_market.ids import InstrumentId
from harness_market.providers.base import HistorySource
from harness_market.session import IST
from harness_market.types import TimeBar


class ContractError(AssertionError):
    pass


def check_history_source(
    source: HistorySource, instrument: InstrumentId, start: date, end: date
) -> list[TimeBar]:
    """``instrument`` must have data between ``start`` and ``end``."""

    def need(ok: bool, what: str) -> None:
        if not ok:
            raise ContractError(f"{source.name}: {what}")

    bars = source.daily([instrument], start, end)
    need(bool(bars), f"no bars for {instrument}")
    days = [b.start.astimezone(IST).date() for b in bars]
    need(days == sorted(set(days)), "days are out of order or repeated")
    need(start <= days[0] and days[-1] <= end, "a bar is outside the asked dates")
    for bar in bars:
        need(bar.instrument == instrument, "a bar belongs to another instrument")
        need(bar.interval == "1d", "a daily bar is not marked 1d")
        need(bar.start.utcoffset() is not None, "a time has no zone")
        prices = (bar.open, bar.high, bar.low, bar.close)
        need(all(isinstance(p, Decimal) and p > 0 for p in prices), "a price is not a Decimal")
        need(bar.low <= min(bar.open, bar.close), "low is above open or close")
        need(bar.high >= max(bar.open, bar.close), "high is below open or close")
        need(bar.volume >= 0, "volume is negative")
    unknown = InstrumentId.of("NOSUCHSTOCK", instrument.exchange)
    need(source.daily([unknown], start, end) == [], "an unknown stock gave bars")
    return bars
