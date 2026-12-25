"""Checks every ``HistorySource`` and ``TickSource`` must pass, run in each provider's tests."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Sequence
from datetime import date, timedelta
from decimal import Decimal

from harness_market.ids import InstrumentId
from harness_market.providers.base import HistorySource, TickSource
from harness_market.session import IST
from harness_market.types import Tick, TimeBar

# How far a provider's clock may run ahead of ours.
_CLOCK_SKEW = timedelta(seconds=5)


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


async def check_tick_source(
    source: TickSource,
    instruments: Sequence[InstrumentId],
    *,
    ticks: int = 20,
    wait: float = 5.0,
) -> list[Tick]:
    """``instruments`` must send a price within ``wait`` seconds. The stream is opened twice, as
    the feed opens it again after a drop. Returns the ticks of the first time."""

    def need(ok: bool, what: str) -> None:
        if not ok:
            raise ContractError(f"{source.name}: {what}")

    first = await _take(source, instruments, ticks, wait)
    again = await _take(source, instruments, ticks, wait)
    need(bool(first), "no tick arrived")
    need(bool(again), "no tick arrived after the stream was opened again")
    for tick in [*first, *again]:
        need(tick.instrument in instruments, f"a tick for {tick.instrument}, which was not asked")
        need(isinstance(tick.price, Decimal) and tick.price > 0, "a price is not a Decimal")
        need(isinstance(tick.quantity, int) and tick.quantity >= 0, "a quantity is not a count")
        need(tick.day_volume is None or tick.day_volume >= 0, "volume is negative")
        need(tick.exchange_ts - tick.received_ts <= _CLOCK_SKEW, "a tick from the future")
        need(tick.synthetic == source.synthetic, "made-up and real prices are mixed up")
        need(bool(tick.source), "a tick names no source")
    return first


async def _take(
    source: TickSource, instruments: Sequence[InstrumentId], ticks: int, wait: float
) -> list[Tick]:
    got: list[Tick] = []
    stream = source.stream(instruments)
    try:
        async with asyncio.timeout(wait):
            async for tick in stream:
                got.append(tick)
                if len(got) >= ticks:
                    break
    except TimeoutError:
        pass  # a quiet source: what came in time is judged
    finally:
        if isinstance(stream, AsyncGenerator):
            await stream.aclose()
    return got
