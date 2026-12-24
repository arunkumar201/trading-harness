"""Made-up prices for running everything with no keys. Always labelled as sample data.

Daily bars come from ``harness.market.SyntheticProvider``, so they match what the rest of the app
shows. Its companies are invented; asking for a real ticker returns nothing.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from harness.market import SyntheticProvider, listings
from harness.tools import ToolError

from harness_market.ids import InstrumentId
from harness_market.session import IST, OPEN, CalendarGap, MarketCalendar, Phase, Session
from harness_market.types import Tick, TimeBar, price

_TICK_SIZE = Decimal("0.05")


def practice_clock(
    now: Callable[[], datetime] = lambda: datetime.now(IST),
    calendar: MarketCalendar | None = None,
) -> Callable[[], datetime]:
    """For sample data only. While the market is shut it pretends to be 10:00 on the last
    trading day and runs on from there, so the app has moving prices at any hour."""
    calendar = calendar or MarketCalendar()
    started = now().astimezone(IST)

    def session(day: date) -> Session | None:
        try:
            return calendar.session(day)
        except CalendarGap:
            return None

    today = session(started.date())
    if today is not None and today.phase(started) is Phase.CONTINUOUS:
        return now
    day = started.date()
    if today is None or started < today.open:
        day -= timedelta(days=1)
    while session(day) is None:
        day -= timedelta(days=1)
    pretend = datetime.combine(day, time(10, 0), IST)
    return lambda: pretend + (now() - started)


class SampleSource:
    name = "sample"
    synthetic = True
    adjusted = True

    def __init__(
        self,
        provider: SyntheticProvider | None = None,
        *,
        seed: int = 7,
        ticks_per_second: float = 10.0,
        clock: Callable[[], datetime] = lambda: datetime.now(IST),
    ) -> None:
        self.provider = provider or SyntheticProvider(seed=seed)
        self.seed = seed
        self.ticks_per_second = ticks_per_second
        self.clock = clock

    def instruments(self) -> list[InstrumentId]:
        return [InstrumentId.of(i.symbol) for i in self.provider.instruments()]

    def daily(self, instruments: Sequence[InstrumentId], start: date, end: date) -> list[TimeBar]:
        out = []
        known = {InstrumentId.of(i.symbol) for i in listings(self.provider)}
        for instrument in instruments:
            if instrument not in known:
                continue
            try:
                bars, _ = self.provider.bars(instrument.key, start=start, end=end)
            except ToolError:  # no session in that range
                continue
            out += [
                TimeBar(
                    instrument=instrument,
                    interval="1d",
                    start=datetime.combine(b.date, OPEN, IST),
                    open=price(b.open),
                    high=price(b.high),
                    low=price(b.low),
                    close=price(b.close),
                    volume=b.volume,
                    source=self.name,
                )
                for b in bars
            ]
        return out

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        """A random walk from each stock's last close, stamped with the clock's time.

        The market's hours still apply downstream, so outside them nothing is accepted.
        """
        rng = random.Random(self.seed)  # noqa: S311 - made-up prices
        day = self.provider.last_session()
        start = datetime.combine(day, time(0), IST).date()
        last = {b.instrument: b.close for b in self.daily(instruments, start, day)}
        if not last:
            return
        names = list(last)
        for seq in range(1, 2**62):
            instrument = names[rng.randrange(len(names))]
            step = _TICK_SIZE * rng.choice((-2, -1, -1, 0, 1, 1, 2))
            last[instrument] = max(_TICK_SIZE, last[instrument] + step)
            now = self.clock()
            yield Tick(
                instrument=instrument,
                price=price(last[instrument]),
                quantity=rng.randrange(1, 200),
                exchange_ts=now,
                received_ts=now,
                source=self.name,
                seq=seq,
                synthetic=True,
            )
            await asyncio.sleep(1.0 / self.ticks_per_second)
