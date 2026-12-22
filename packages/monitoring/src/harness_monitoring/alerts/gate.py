"""Decides whether a quote may be acted on. A doubtful price is dropped, never guessed at."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from ..calendar import CalendarError, Session, TradingCalendar
from ..types import Quote

GateResult = Literal[
    "accepted",
    "bad_price",
    "bad_time",
    "future",
    "stale",
    "late",
    "duplicate",
    "market_closed",
    "no_calendar",
]
_Seen = tuple[datetime, object, int | None]


class QuoteGate:
    """``exchange_ts`` must be the feed's own time for the update.

    A feed that repeats an old last-trade time on every update would be judged stale, and rightly:
    it doesn't show that the price is current.
    """

    def __init__(
        self,
        calendar: TradingCalendar,
        *,
        max_age: timedelta = timedelta(seconds=10),
        max_skew: timedelta = timedelta(seconds=2),
    ) -> None:
        self._calendar = calendar
        self._max_age = max_age
        self._max_skew = max_skew
        self._last: dict[tuple[str, bool], _Seen] = {}
        self._session: Session | None = None

    def check(self, quote: Quote, now: datetime) -> tuple[GateResult, Session | None]:
        """The session comes back only with ``accepted``."""
        at = quote.exchange_ts
        if at.tzinfo is None or quote.received_ts.tzinfo is None:
            return "bad_time", None
        if not quote.price.is_finite() or quote.price <= 0:
            return "bad_price", None
        if at > now + self._max_skew:
            return "future", None
        if now - at > self._max_age:
            return "stale", None
        key = (quote.instrument_id, quote.is_sample)
        seen = (at, quote.price, quote.day_volume)
        last = self._last.get(key)
        if last is not None:
            if at < last[0]:
                return "late", None
            if seen == last:
                return "duplicate", None
        session = self._session
        if session is None or not session.contains(at):
            try:
                session = self._calendar.session(self._calendar.local_date(at))
            except CalendarError:
                return "no_calendar", None
            if session is None or not session.contains(at):
                return "market_closed", None
            self._session = session
        self._last[key] = seen
        return "accepted", session

    def last_accepted(self, instrument_id: str, *, is_sample: bool = False) -> datetime | None:
        seen = self._last.get((instrument_id, is_sample))
        return None if seen is None else seen[0]
