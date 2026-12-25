"""What a paper account needs to trade in a market outside India, beside the Indian one.

Such a market has days, hours, prices, charges and a currency of its own. Its days are those of its
own time zone: a session in New York ends when it is already the next day in India.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from decimal import Decimal
from typing import Protocol

from harness.domain import DataMeta, Instrument
from harness.exchange import ExchangeRules
from harness.market import Bar
from harness.ports import TradingCalendar
from harness.tools import ToolError


class MarketAbroad(Protocol):
    @property
    def synthetic(self) -> bool: ...

    @property
    def rules(self) -> ExchangeRules: ...

    def instruments(self) -> Sequence[Instrument]: ...

    def last_session(self) -> date:
        """The newest session that is over and has prices. Asked on every use of an account."""
        ...

    def closes(
        self, symbols: Iterable[str], start: date, end: date, /
    ) -> Mapping[date, Mapping[str, Decimal]]:
        """Each session from ``start`` to ``end``, oldest first, with the closes that there are."""
        ...

    def bars(self, symbol: str, start: date | None = None) -> tuple[list[Bar], DataMeta]:
        """Its daily prices for a chart. Raises ``UnknownSymbol``."""
        ...


@dataclass(frozen=True, slots=True)
class KnownRate:
    """Rupees for one unit of a currency, and where that is from."""

    value: Decimal
    as_of: datetime | None = None
    source: str | None = None
    synthetic: bool | None = None


Rates = Callable[[str, date], KnownRate | Decimal | None]
"""The rate of a currency as it was known on a day. None when there is none to go by, or only one
that is too old."""


def is_fresh(calendar: TradingCalendar, day: date, now: datetime, zone: tzinfo, most: int) -> bool:
    """Whether at most ``most`` sessions have ended since that of ``day``. False for days that no
    holiday list covers."""
    today = now.astimezone(zone).date()
    if day > today:
        return False
    try:
        for _ in range(most + 1):
            day = calendar.add_sessions(day, 1)
            session = calendar.session(day)
            if session is None or session.close > now:
                return True
    except ToolError:
        pass
    return False


__all__ = ["KnownRate", "MarketAbroad", "Rates", "is_fresh"]
