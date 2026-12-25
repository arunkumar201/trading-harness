"""Made-up US companies with made-up daily prices in dollars. None of them exists.

With the US market closed, which is the default, there are no companies and no prices here.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal

from harness.domain import Bar, DataMeta, Instrument, InstrumentId, Price, Quantity, us_market_open
from harness.ports import TradingCalendar
from harness.sample.trades import PROVIDER, SEED

FIRST_DAY = date(2026, 1, 2)
_CENT = Decimal("0.01")
# Longer than any real US symbol, so that none can be mistaken for one.
_COMPANIES = (
    ("NYSE", "HARBYLUX", "Harbylux Foods", "Consumer staples", 6400),
    ("NYSE", "PRAIVANE", "Praivane Energy", "Energy", 3875),
    ("NYSE", "OAKLEDGR", "Oakledgr Bancorp", "Financials", 11250),
    ("NASDAQ", "COBALTYN", "Cobaltyn Software", "Technology", 21480),
    ("NASDAQ", "QUILLMOR", "Quillmor Robotics", "Technology", 9210),
    ("NASDAQ", "FERNOVIX", "Fernovix Biotech", "Health care", 2760),
)
"""Exchange, symbol, name, sector and first price in cents."""


class UsSampleMarket:
    """A ``HistorySource`` that is the same on every run for one seed.

    ``calendars`` holds each exchange's trading days by its code, and ``end`` is the last day with
    prices. A year that a calendar has no list for raises its error.
    """

    name = PROVIDER
    synthetic = True
    adjusted = True

    def __init__(
        self, calendars: Mapping[str, TradingCalendar], end: date, *, seed: int = SEED
    ) -> None:
        self._calendars = calendars
        self._end = end
        self._seed = seed

    def instruments(self) -> list[Instrument]:
        if not us_market_open():
            return []
        return [
            # The symbol carries its exchange, as a BSE listing's does, so prices never mix.
            Instrument(
                symbol=f"{exchange}:{symbol}",
                name=f"{name} (sample)",
                sector=sector,
                exchange=exchange,
            )
            for exchange, symbol, name, sector, _ in _COMPANIES
        ]

    def meta(self) -> DataMeta:
        return DataMeta(
            source="Made-up US sample prices",
            as_of=self._end,
            adjusted=True,
            synthetic=True,
            issues=["These companies and prices are made up."],
        )

    def daily(self, instruments: Sequence[InstrumentId], start: date, end: date, /) -> list[Bar]:
        if not us_market_open():
            return []
        first = {f"{exchange}:{symbol}": cents for exchange, symbol, _, _, cents in _COMPANIES}
        return [
            bar
            for instrument in instruments
            if instrument in first
            for bar in self._bars(instrument, first[instrument], start, min(end, self._end))
        ]

    def _bars(self, instrument: InstrumentId, cents: int, start: date, end: date) -> list[Bar]:
        """Always walked from the first day, so a past day keeps its price."""
        calendar = self._calendars[instrument.exchange]
        rng = random.Random(f"{self._seed}:{instrument}")  # noqa: S311 - made-up prices
        out, day, close = [], FIRST_DAY, cents
        while day <= end:
            session = calendar.session(day)
            if session is not None:
                opens = _moved(close, 0.01, rng)
                close = _moved(opens, 0.04, rng)
                high = max(opens, close) + int(opens * 0.01 * rng.random())
                low = max(1, min(opens, close) - int(opens * 0.01 * rng.random()))
                volume = 500_000 + int(4_500_000 * rng.random())
                if day >= start:
                    out.append(
                        Bar(
                            instrument_id=instrument,
                            interval="1d",
                            start=session.open,
                            open=_dollars(opens),
                            high=_dollars(high),
                            low=_dollars(low),
                            close=_dollars(close),
                            volume=Quantity(volume),
                            provider=self.name,
                        )
                    )
            day += timedelta(days=1)
        return out


def _moved(cents: int, width: float, rng: random.Random) -> int:
    """Up or down by at most half of ``width``, and never below one dollar."""
    return max(100, round(cents * (1 + width * (rng.random() - 0.5))))


def _dollars(cents: int) -> Price:
    return Price(cents * _CENT)
