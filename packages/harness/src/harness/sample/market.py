"""Made-up companies behind the interfaces in ``harness.ports``."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import date, datetime, time
from decimal import Decimal

from harness.calendar import IST
from harness.domain import Bar, Instrument, InstrumentId, Price, Quantity, Quote
from harness.market import SyntheticProvider
from harness.risk import InstrumentRule
from harness.sample.replay import ReplayQuotes
from harness.sample.trades import PROVIDER, SEED, Trade, make_trades
from harness.tools import ToolError

OPEN = time(9, 15)


class SampleMarket:
    """Instruments, daily history and quotes that are the same on every run for one seed.

    Prices are those of ``SyntheticProvider``, so they match what the app shows.
    """

    name = PROVIDER
    synthetic = True
    adjusted = True

    def __init__(
        self, seed: int = SEED, end: date | None = None, *, speed: float | None = 1.0
    ) -> None:
        """``end`` is the last day with prices. ``speed`` is how fast ``stream`` plays, as in
        ``ReplayQuotes``."""
        self.provider = SyntheticProvider(seed=seed, end=end)
        self.seed = seed
        self.speed = speed

    def instruments(self) -> list[Instrument]:
        return self.provider.instruments()

    def rules(self) -> dict[str, InstrumentRule]:
        """Tick size and circuit band by symbol, shaped like NSE's: a finer tick below 250
        rupees, and a narrower band for some stocks. Fits ``RiskLimits.instrument_rules``."""
        symbols = [i.symbol for i in self.instruments()]
        last = self.provider.panel(symbols)["close"].iloc[-1]
        return {
            symbol: InstrumentRule(
                tick_size=Decimal("0.01") if last[symbol] < 250 else Decimal("0.05"),
                circuit_band_pct=10 if n % 4 == 3 else 20,
            )
            for n, symbol in enumerate(symbols)
        }

    def daily(self, instruments: Sequence[InstrumentId], start: date, end: date, /) -> list[Bar]:
        known = {InstrumentId.of(i.symbol) for i in self.instruments()}
        out = []
        for instrument in instruments:
            if instrument not in known:
                continue
            try:
                bars, _ = self.provider.bars(instrument.symbol, start, end)
            except ToolError:  # no session in that range
                continue
            out += [
                Bar(
                    instrument_id=instrument,
                    interval="1d",
                    start=datetime.combine(b.date, OPEN, IST),
                    open=_price(b.open),
                    high=_price(b.high),
                    low=_price(b.low),
                    close=_price(b.close),
                    volume=Quantity(b.volume),
                    provider=self.name,
                )
                for b in bars
            ]
        return out

    def trades(self, instruments: Sequence[InstrumentId], day: date) -> list[Trade]:
        """Every trade of one session, in the order received. They add up to that day's bar."""
        return make_trades(self.daily(instruments, day, day), self.seed)

    async def stream(self, instruments: Sequence[InstrumentId], /) -> AsyncIterator[Quote]:
        """The last session's quotes, with that session's times."""
        trades = self.trades(instruments, self.provider.last_session())
        async for quote in ReplayQuotes(trades, speed=self.speed).stream(instruments):
            yield quote


def _price(value: float) -> Price:
    return Price(Decimal(str(value)))
