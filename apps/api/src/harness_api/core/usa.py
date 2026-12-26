"""The made-up US shares, with the days and rules of their exchanges, joined to paper trading.

``harness.paper`` takes an ``AmericanMarket`` for each US exchange beside its Indian one. Days and
hours are New York's, charges come from the dated table in dollars, and a price moves in cents.
Everything here is sample data, and there is nothing of it while ``US_SAMPLE_MARKET`` is off.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from harness.abroad import KnownRate
from harness.calendar import IST
from harness.domain import RUPEES, Clock, DataMeta, Instrument, InstrumentId, us_market_open
from harness.market import Bar, UnknownSymbol
from harness.markets import US_MARKETS
from harness.money import money
from harness.risk import InstrumentRule
from harness.sample import UsSampleMarket
from harness.sample.us import FIRST_DAY
from harness.tools import ToolError
from harness_market import MarketCalendar
from harness_market.exchange_rates import NoRate, RateHistory, sample_rates

from harness_api.core.india import DatedCharges, why_shut

_RATE_DAYS = timedelta(days=14)  # longer than any rate may be old


class AmericanRules:
    """``harness.exchange.ExchangeRules`` for one US exchange. There is no daily price band."""

    def __init__(self, exchange: str) -> None:
        self.calendar = MarketCalendar(exchange=exchange)
        self.charges = DatedCharges()
        self._rule = InstrumentRule(tick_size=US_MARKETS[exchange].price_step)

    def instrument(self, symbol: str) -> InstrumentId:
        return InstrumentId(symbol)

    def shut(self, day: date) -> str | None:
        return why_shut(self.calendar, day)

    def rule(self, symbol: str, day: date) -> InstrumentRule | None:
        return self._rule


class AmericanMarket:
    """``harness.abroad.MarketAbroad`` for the made-up shares of one US exchange."""

    synthetic = True

    def __init__(self, exchange: str, clock: Clock) -> None:
        self.rules = AmericanRules(exchange)
        self._exchange = exchange
        self._clock = clock

    def _prices(self, end: date) -> UsSampleMarket:
        return UsSampleMarket({self._exchange: self.rules.calendar}, end)

    def instruments(self) -> list[Instrument]:
        found = self._prices(FIRST_DAY).instruments()
        return [each for each in found if each.exchange == self._exchange]

    def last_session(self) -> date:
        """A year without a holiday list has no sessions here, so its prices end with the year
        before."""
        now, calendar = self._clock(), self.rules.calendar
        day = now.astimezone(calendar.time_zone).date()
        while day >= FIRST_DAY:
            session = calendar.session(day) if calendar.covers(day) else None
            if session is not None and session.close <= now:
                break
            day -= timedelta(days=1)
        return day

    def bars(
        self, symbol: str, start: date | None = None, end: date | None = None
    ) -> tuple[list[Bar], DataMeta]:
        """Daily bars up to ``end`` or the newest session, whichever is first."""
        last = self.last_session()
        until, prices = last if end is None else min(end, last), self._prices(last)
        if symbol not in {each.symbol for each in prices.instruments()}:
            raise _unknown(symbol)
        found = prices.daily([InstrumentId(symbol)], start or FIRST_DAY, until)
        if not found:
            raise ToolError(f"There are no prices for {symbol} in that date range.")
        bars = [
            Bar(
                date=bar.start.astimezone(self.rules.calendar.time_zone).date(),
                open=float(bar.open),
                high=float(bar.high),
                low=float(bar.low),
                close=float(bar.close),
                volume=int(bar.volume),
            )
            for bar in found
        ]
        return bars, prices.meta()

    def closes(
        self, symbols: Iterable[str], start: date, end: date
    ) -> Mapping[date, Mapping[str, Decimal]]:
        found: dict[date, dict[str, Decimal]] = {
            day: {} for day in self.rules.calendar.sessions(start, min(end, self.last_session()))
        }
        if not found:
            return found
        ids = [_named(symbol) for symbol in symbols]
        for bar in self._prices(max(found)).daily(ids, min(found), max(found)):
            day = bar.start.astimezone(self.rules.calendar.time_zone).date()
            found[day][bar.instrument_id.key] = money(Decimal(bar.close))
        return found


def _named(symbol: str) -> InstrumentId:
    try:
        return InstrumentId(symbol)
    except ValueError as error:  # such as NYSE:BRK.B, which no share here is called
        raise _unknown(symbol) from error


def _unknown(symbol: str) -> UnknownSymbol:
    return UnknownSymbol(
        f"There are no prices for {symbol}. These are made-up companies in the US."
    )


def american_markets(clock: Clock) -> dict[str, AmericanMarket]:
    """By exchange. Empty while the setting keeps the US market closed."""
    return {code: AmericanMarket(code, clock) for code in US_MARKETS} if us_market_open() else {}


class SampleRates:
    """Made-up rupees for a dollar, as a paper account asks for them."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def __call__(self, currency: str, day: date) -> KnownRate | None:
        """The newest rate that was known by the end of ``day``, and by now."""
        at = min(datetime.combine(day, time.max, IST), self._clock())
        try:
            rate = RateHistory(sample_rates(day - _RATE_DAYS, day)).rate_at(currency, RUPEES, at)
        except NoRate:
            return None
        return KnownRate(rate.value, rate.as_of, rate.source, rate.synthetic)


__all__ = ["AmericanMarket", "AmericanRules", "SampleRates", "american_markets"]
