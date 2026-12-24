"""The rules of the Indian cash market, joined to paper trading.

Holidays and hours come from the exchange calendar, tick, lot and price band from the instrument
master, and charges from the dated table, each for the day in question. Splits and bonuses come with
the prices. ``PaperService`` gives ``IndianRules`` to the account, in the API and in ``core``.

``fill_rules`` is for orders that fill from single trades. No live trades reach ``core`` yet, so
nothing in the app calls it.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import structlog
from harness.calendar import CalendarGap, SessionCalendar
from harness.domain import ChargeableTrade, ChargeBreakdown, InstrumentId, Money
from harness.exchange import with_rule
from harness.execution import IndianMarketRules, RuleSettings, StockDay
from harness.market import MarketDataProvider
from harness.money import exact, money
from harness.risk import InstrumentRule, RiskLimits
from harness_backtest.charges import Exchange, charges_for, earliest_day
from harness_market import InstrumentMaster, MarketCalendar
from harness_market.reference import InstrumentVersion
from harness_market.session import CALENDARS, EXTRA_HOLIDAYS

from harness_api.paper import PaperService

log = structlog.get_logger("harness_api.core")

_EXCHANGE: Exchange = (
    "NSE"  # of a symbol that names none, and whose holidays count. BSE keeps the same
)


class DatedCharges:
    """The delivery charges of the trade's day. A day before the table starts pays its first row."""

    def charges(self, trade: ChargeableTrade, /) -> ChargeBreakdown:
        exchange: Exchange = "BSE" if trade.instrument_id.exchange == "BSE" else "NSE"
        day = max(trade.day, earliest_day(exchange))
        value = Decimal(trade.price) * int(trade.quantity)
        parts = charges_for(day, trade.side, value, exchange=exchange)
        return ChargeBreakdown(**{name: Money(part) for name, part in asdict(parts).items()})


class InstrumentFile:
    """The instrument master in a CSV file, read again when the file changes.

    A new version that can't be read is logged, and the last good one stays in use.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._stamp = self._look()
        self._master = _read(path)

    def master(self) -> InstrumentMaster:
        try:
            stamp = self._look()
            if stamp != self._stamp:
                self._stamp = stamp  # first, so that a bad file is reported once
                self._master = _read(self._path)
        except (OSError, ValueError) as error:
            log.error("instrument_list_unreadable", error=str(error))
        return self._master

    def _look(self) -> tuple[int, int]:
        found = os.stat(self._path)
        return found.st_mtime_ns, found.st_size


def _read(path: Path) -> InstrumentMaster:
    master = InstrumentMaster.from_csv(path)
    for version in master.versions:
        _rule(version)  # a tick or band that no order could be checked with is found here
    return master


def _rule(version: InstrumentVersion) -> InstrumentRule:
    band = version.circuit_band_pct
    return InstrumentRule(
        tick_size=version.tick_size,
        lot_size=version.lot_size,
        circuit_band_pct=None if band is None else float(band),
    )


class IndianRules:
    """``harness.exchange.ExchangeRules`` for NSE.

    Without an instrument file nothing is known about single stocks, and the account's own limits
    count alone. ``assume_weekdays`` lets a year without a holiday list pass, for sample prices.
    """

    def __init__(
        self, instruments: InstrumentFile | None = None, *, assume_weekdays: bool = False
    ) -> None:
        base = SessionCalendar(EXTRA_HOLIDAYS, assume_weekdays=True) if assume_weekdays else None
        self.calendar = MarketCalendar(base)
        self.charges = DatedCharges()
        self._instruments = instruments

    def instrument(self, symbol: str) -> InstrumentId:
        return InstrumentId.of(symbol, _EXCHANGE)

    def shut(self, day: date) -> str | None:
        try:
            if self.calendar.session(day) is not None:
                return None
        except CalendarGap as gap:
            return str(gap)
        year = CALENDARS.get((_EXCHANGE, day.year))
        why = None if year is None else year.holidays.get(day)
        why = why or ("weekend" if day.weekday() >= 5 else "holiday")
        told = f"{_EXCHANGE} is shut on {_long(day)} ({why})."
        try:
            return f"{told} The next session is on {_long(self.calendar.add_sessions(day, 1))}."
        except CalendarGap:
            return told

    def rule(self, symbol: str, day: date) -> InstrumentRule | None:
        if self._instruments is None:
            return InstrumentRule()
        version = self._instruments.master().find(self.instrument(symbol), day)
        return None if version is None else _rule(version)

    def fill_rules(
        self,
        provider: MarketDataProvider,
        paper: PaperService,
        settings: RuleSettings | None = None,
    ) -> IndianMarketRules:
        """Rules for a ``PaperExecution`` that fills the orders of ``paper`` from single trades."""
        return IndianMarketRules(self._stock(provider, paper), _settled(paper), settings)

    def _stock(
        self, provider: MarketDataProvider, paper: PaperService
    ) -> Callable[[InstrumentId, date], StockDay | None]:
        closes: dict[tuple[InstrumentId, date], Decimal | None] = {}

        def stock(instrument: InstrumentId, day: date) -> StockDay | None:
            """None also when there is no earlier close: its band can't be worked out then."""
            symbol = instrument.key
            rule = self.rule(symbol, day)
            if rule is None:
                return None
            key = (instrument, day)
            if key not in closes:  # read once a day, since this runs for every possible fill
                closes[key] = _previous_close(provider, symbol, day)
            if closes[key] is None:
                return None
            saved = paper.saved
            limits = (
                RiskLimits() if saved is None else RiskLimits.model_validate(saved[1]["limits"])
            )
            limits = with_rule(limits, symbol, rule)
            return StockDay(
                tick=limits.tick(symbol), band=limits.band(symbol), previous_close=closes[key]
            )

        return stock


def _settled(paper: PaperService) -> Callable[[InstrumentId], int]:
    def settled(instrument: InstrumentId) -> int:
        """Shares held, less those bought in the account's session. ``core`` saves every fill
        before it looks at the next trade, so the saved account is up to date."""
        saved = paper.saved
        held = None if saved is None else saved[1]["positions"].get(instrument.key)
        return 0 if held is None else held["quantity"] - held["bought_this_session"]

    return settled


def _previous_close(provider: MarketDataProvider, symbol: str, day: date) -> Decimal | None:
    """The last close before ``day``, for one share as it is on ``day``."""
    since, until = day - timedelta(days=30), day - timedelta(days=1)
    closes = provider.raw_closes([symbol], start=since, end=until)[symbol].dropna()
    if closes.empty:
        return None
    price, last = exact(float(closes.iloc[-1])), closes.index[-1].date()
    for action in provider.share_actions([symbol], last + timedelta(days=1), day):
        price /= exact(action.ratio)
    return money(price)


def _long(day: date) -> str:
    return f"{day:%A} {day.day} {day:%B %Y}"


def indian_rules(provider: MarketDataProvider, instruments_file: Path | None) -> IndianRules:
    """The rules for ``provider``'s stocks. Made-up companies are on no exchange's list, so for
    sample prices the file isn't read."""
    if provider.synthetic:
        return IndianRules(assume_weekdays=True)
    if instruments_file is None:
        log.warning("instrument_list_missing", setting="INSTRUMENTS_FILE")
        return IndianRules()
    return IndianRules(InstrumentFile(instruments_file))


__all__ = ["DatedCharges", "IndianRules", "InstrumentFile", "indian_rules"]
