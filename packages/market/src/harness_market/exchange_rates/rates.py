"""Exchange rates as published, and the one that was known at a moment."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from harness.domain import as_utc

from harness_market.session import IST


class NoRate(LookupError):
    """No rate may be used at that moment. The message says why, for the person who asked."""


@dataclass(frozen=True, slots=True)
class Rate:
    base: str
    """ISO 4217 code, such as ``USD``."""
    quote: str
    value: Decimal
    """How much of ``quote`` one unit of ``base`` was worth."""
    source: str
    as_of: datetime
    """The moment the rate is from."""
    known_at: datetime
    """When this system could first have known it. Decides what a past view may use. A corrected
    rate has the same ``as_of`` and a later ``known_at``: keep both records."""
    synthetic: bool = False

    def __post_init__(self) -> None:
        for code in (self.base, self.quote):
            if not re.fullmatch("[A-Z]{3}", code):
                raise ValueError(f"A currency is three capital letters, not {code!r}.")
        if self.base == self.quote:
            raise ValueError(f"A rate needs two currencies, not {self.base} twice.")
        if not isinstance(self.value, Decimal) or not self.value.is_finite() or self.value <= 0:
            raise ValueError(f"A rate is a Decimal above zero, not {self.value!r}.")
        if not self.source.strip():
            raise ValueError("A rate needs a source.")
        if as_utc(self.known_at) < as_utc(self.as_of):
            raise ValueError(f"known_at is before as_of: {self}")


class RateHistory:
    def __init__(self, rates: Iterable[Rate], max_age: timedelta = timedelta(days=5)) -> None:
        """Give each pair in one direction. The default ``max_age`` lets a long weekend pass."""
        self._rates = list(rates)
        self._max_age = max_age
        pairs = {(rate.base, rate.quote) for rate in self._rates}
        seen: dict[object, Rate] = {}
        for rate in self._rates:
            if (rate.quote, rate.base) in pairs:
                raise ValueError(f"Give {rate.base} and {rate.quote} in one direction only.")
            old = seen.setdefault((rate.base, rate.quote, rate.as_of, rate.known_at), rate)
            if old != rate:
                raise ValueError(f"Two different rates became known together: {old} and {rate}")

    def rate_at(self, one: str, other: str, at: datetime) -> Rate:
        """The newest rate known at ``at``, as its latest record said then.

        The order of the two currencies doesn't matter: read ``base`` and ``quote`` of the answer.
        """
        at = as_utc(at)
        known = [r for r in self._rates if {r.base, r.quote} == {one, other} and r.known_at <= at]
        if not known:
            raise NoRate(f"No rate: no {one}/{other} rate was known at {_shown(at)}.")
        newest = max(known, key=lambda rate: (rate.as_of, rate.known_at))
        if at - newest.as_of > self._max_age:
            days = self._max_age / timedelta(days=1)
            raise NoRate(
                f"No rate: the last {newest.base}/{newest.quote} rate known at {_shown(at)} is "
                f"from {_shown(newest.as_of)}. That is older than {days:g} day{'s' * (days != 1)}, "
                "the most allowed."
            )
        return newest


def _shown(at: datetime) -> str:
    local = at.astimezone(IST)
    return f"{local.day} {local:%B %Y, %H:%M} IST"
