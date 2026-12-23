"""Corporate actions as events, and adjusted prices that name the events they used.

Raw bars stay as they were traded. ``adjust`` makes a second series on the share basis of the
``as_of`` day: every price before an ex-date is multiplied by that day's factor, and every volume
by the shares one old share became. Factors are exact fractions, rounded once at the end.

An action belongs to one instrument id. A stock on both exchanges needs one event for each.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from harness_market.ids import InstrumentId
from harness_market.session import AUCTION_END, CLOSE, CLOSING_AUCTION_FROM, IST
from harness_market.types import TimeBar


class ActionType(StrEnum):
    SPLIT = "split"
    """``ratio`` is (new shares, old shares): 5-for-1 is (5, 1), a 10-into-1 merge (1, 10)."""
    BONUS = "bonus"
    """``ratio`` is (free shares, shares held), as announced in India: 1:1 doubles the holding."""
    CASH_DIVIDEND = "cash_dividend"
    """``amount`` is rupees per share."""
    RIGHTS = "rights"
    """``ratio`` is (offered, held) and ``amount`` the price of one. No adjustment yet."""
    MERGER = "merger"
    """``ratio`` is (new shares, old shares), ``amount`` any cash per share. No adjustment yet."""
    SYMBOL_CHANGE = "symbol_change"
    """No terms. ``InstrumentMaster`` holds the names. No adjustment yet."""


SUPPORTED = frozenset({ActionType.SPLIT, ActionType.BONUS, ActionType.CASH_DIVIDEND})
# type: (needs a ratio, needs an amount). None means optional.
_TERMS: dict[ActionType, tuple[bool, bool | None]] = {
    ActionType.SPLIT: (True, False),
    ActionType.BONUS: (True, False),
    ActionType.CASH_DIVIDEND: (False, True),
    ActionType.RIGHTS: (True, True),
    ActionType.MERGER: (True, None),
    ActionType.SYMBOL_CHANGE: (False, False),
}


class UnsupportedAction(ValueError):
    """The action matters here and there is no code for its type yet."""


@dataclass(frozen=True, slots=True)
class CorporateAction:
    instrument: InstrumentId
    type: ActionType
    ex_date: date
    """The first day the shares trade without the benefit."""
    record_date: date | None
    announced_at: datetime
    available_at: datetime
    """When this system could first have known it. Decides what a past view may use."""
    source: str
    ratio: tuple[int, int] | None = None
    """Its meaning depends on the type, see ``ActionType``."""
    amount: Decimal | None = None
    action_id: str | None = None
    """The same on a corrected record and the one it corrects. Keep both: the newest that was
    available counts. A record without an id is never replaced."""

    def __post_init__(self) -> None:
        if not isinstance(self.instrument, InstrumentId):
            raise ValueError(f"instrument must be an InstrumentId, not {self.instrument!r}.")
        if not isinstance(self.type, ActionType):
            raise ValueError(f"type must be an ActionType, not {self.type!r}.")
        if not _is_day(self.ex_date):
            raise ValueError(f"ex_date must be a date, not {self.ex_date!r}.")
        if self.record_date is not None and not _is_day(self.record_date):
            raise ValueError(f"record_date must be a date, not {self.record_date!r}.")
        if self.record_date is not None and self.record_date < self.ex_date:
            raise ValueError(f"The record date is before the ex-date: {self}")
        _need_zone("announced_at", self.announced_at)
        _need_zone("available_at", self.available_at)
        if self.available_at < self.announced_at:
            raise ValueError(f"available_at is before announced_at: {self}")
        if not self.source.strip():
            raise ValueError("source must not be empty.")
        needs_ratio, needs_amount = _TERMS[self.type]
        if needs_ratio != (self.ratio is not None):
            raise ValueError(f"A {self.type} {'needs a' if needs_ratio else 'has no'} ratio.")
        if needs_amount is not None and needs_amount != (self.amount is not None):
            raise ValueError(f"A {self.type} {'needs an' if needs_amount else 'has no'} amount.")
        if self.ratio is not None and not (
            isinstance(self.ratio, tuple)
            and len(self.ratio) == 2
            and all(type(part) is int and part > 0 for part in self.ratio)
        ):
            raise ValueError(f"ratio must be two whole numbers above 0, not {self.ratio!r}.")
        if self.type is ActionType.SPLIT and self.ratio and self.ratio[0] == self.ratio[1]:
            raise ValueError(f"A split with the ratio {self.ratio} changes nothing.")
        if self.amount is not None:
            _need_positive("amount", self.amount)


@dataclass(frozen=True, slots=True)
class AdjustedSeries:
    """Bars on the share basis of ``as_of``, and how they were made."""

    bars: tuple[TimeBar, ...]
    as_of: datetime
    include_dividends: bool
    actions: tuple[CorporateAction, ...]
    """The actions that were used, and no others."""
    adjustment_version: str
    """A hash of ``actions``. The same actions give the same text in any order."""


def known_actions(actions: Iterable[CorporateAction], at: datetime) -> list[CorporateAction]:
    """The actions available at ``at``, each corrected one as its newest record said then."""
    _need_zone("at", at)
    newest: dict[object, CorporateAction] = {}
    for action in actions:
        if action.available_at > at:
            continue
        key = action if action.action_id is None else (action.instrument, action.action_id)
        old = newest.get(key)
        if old is not None and old != action and old.available_at == action.available_at:
            raise ValueError(f"Two records of {action.action_id} became available together.")
        if old is None or old.available_at < action.available_at:
            newest[key] = action
    return list(newest.values())


def adjust(
    bars: Sequence[TimeBar],
    actions: Iterable[CorporateAction],
    as_of: datetime,
    include_dividends: bool,
) -> AdjustedSeries:
    """Adjust the raw bars of one instrument and interval for what was known at ``as_of``.

    An action is used when it is for this instrument, was available at ``as_of``, has reached its
    ex-date by then (India time) and has a bar before that date. Dividends also need
    ``include_dividends``. A used action of a type without support raises.

    The dividend factor needs the raw close before the ex-date, so pass bars up to that day.
    """
    _need_zone("as_of", as_of)
    _check_bars(bars, as_of)
    today = as_of.astimezone(IST).date()
    days = [bar.start.astimezone(IST).date() for bar in bars]
    first = min(days, default=today)
    used = {
        action
        for action in known_actions(actions, as_of)
        if bars
        and action.instrument == bars[0].instrument
        and first < action.ex_date <= today
        and (include_dividends or action.type is not ActionType.CASH_DIVIDEND)
    }

    steps: list[tuple[date, Fraction, Fraction]] = []  # ex-date, price factor, share multiple
    for ex_date in sorted({action.ex_date for action in used}):
        multiple, dividend = _one_day([a for a in used if a.ex_date == ex_date])
        factor = 1 / multiple
        if dividend:
            before = [bar for bar, day in zip(bars, days, strict=True) if day < ex_date]
            last = max(before, key=lambda bar: bar.start)
            if dividend >= last.close:
                raise ValueError(
                    f"{last.instrument} pays {_decimal(dividend, 4)} a share on {ex_date}, "
                    f"but its previous close was {last.close}."
                )
            factor *= 1 - dividend / Fraction(last.close)
        steps.append((ex_date, factor, multiple))

    by_day: dict[date, tuple[Fraction, Fraction]] = {}
    for day in set(days):
        factor = multiple = Fraction(1)
        for ex_date, step_factor, step_multiple in steps:
            if day < ex_date:
                factor *= step_factor
                multiple *= step_multiple
        by_day[day] = factor, multiple

    ordered = tuple(sorted(used, key=_as_text))
    return AdjustedSeries(
        bars=tuple(_scaled(bar, *by_day[day]) for bar, day in zip(bars, days, strict=True)),
        as_of=as_of,
        include_dividends=include_dividends,
        actions=ordered,
        adjustment_version=hashlib.sha256(
            "\n".join(_as_text(action) for action in ordered).encode()
        ).hexdigest()[:16],
    )


@dataclass(frozen=True, slots=True)
class Holding:
    """Shares held. The total cost is kept, because an average can't always be written exactly."""

    instrument: InstrumentId
    quantity: int
    total_cost: Decimal

    def __post_init__(self) -> None:
        if type(self.quantity) is not int or self.quantity < 0:
            raise ValueError(f"quantity must be a whole number, 0 or more: {self.quantity!r}")
        if (
            not isinstance(self.total_cost, Decimal)
            or not self.total_cost.is_finite()
            or self.total_cost < 0
        ):
            raise ValueError(f"total_cost must be a Decimal, 0 or more: {self.total_cost!r}")

    @property
    def average_cost(self) -> Decimal:
        """To four places, for display. Compute with ``total_cost``."""
        if not self.quantity:
            raise ValueError(f"There are no shares of {self.instrument} to average over.")
        return _decimal(Fraction(self.total_cost) / self.quantity, 4)


@dataclass(frozen=True, slots=True)
class HoldingChange:
    holding: Holding
    """After the action, with the total cost it had before. If no share is left, book that cost
    against ``cash``."""
    cash: Decimal
    """Dividend plus the payment for a fraction, to the paisa, before tax."""
    fraction: Fraction
    """The part of a share that was paid out in cash."""


def apply_to_holding(
    holding: Holding,
    actions: Iterable[CorporateAction],
    *,
    fraction_price: Decimal | None = None,
) -> HoldingChange:
    """What the actions of one ex-date do to the shares held at the close before it.

    ``fraction_price`` is what one new share was sold for. It is needed only when the result is not
    a whole number of shares. The caller checks that the actions were known and have gone ex.
    """
    if fraction_price is not None:
        _need_positive("fraction_price", fraction_price)
    todays = set(actions)
    for action in todays:
        if action.instrument != holding.instrument:
            raise ValueError(f"This holding is {holding.instrument}, not {action.instrument}.")
    if len({action.ex_date for action in todays}) > 1:
        raise ValueError("Apply the actions of one ex-date at a time, oldest first.")
    multiple, dividend = _one_day(todays)
    shares = holding.quantity * multiple
    whole = int(shares)
    fraction = shares - whole
    cash = holding.quantity * dividend
    if fraction:
        if fraction_price is None:
            raise ValueError(f"{fraction} of a share is left over, so fraction_price is needed.")
        cash += fraction * Fraction(fraction_price)
    return HoldingChange(replace(holding, quantity=whole), _decimal(cash, 2), fraction)


def _one_day(actions: Iterable[CorporateAction]) -> tuple[Fraction, Fraction]:
    """What one share becomes, and the cash it pays, for the actions of one ex-date.

    The order does not matter. A set of actions that can be read in two ways raises.
    """
    multiple, dividend = Fraction(1), Fraction(0)
    seen: dict[ActionType, list[CorporateAction]] = {}
    for action in actions:
        if action.type not in SUPPORTED:
            raise UnsupportedAction(
                f"There is no adjustment for a {action.type} yet: "
                f"{action.instrument} on {action.ex_date}."
            )
        for other in seen.get(action.type, []):
            # A final and a special dividend do share a day. Anything else is one action twice.
            if (
                action.type is not ActionType.CASH_DIVIDEND
                or action.source != other.source
                or action.amount == other.amount
            ):
                raise ValueError(
                    f"{action.instrument} has two records of a {action.type} on "
                    f"{action.ex_date}. Keep the right one."
                )
        seen.setdefault(action.type, []).append(action)
        if action.ratio is not None:
            top, bottom = action.ratio
            multiple *= Fraction(top + (bottom if action.type is ActionType.BONUS else 0), bottom)
        if action.amount is not None:
            dividend += Fraction(action.amount)
        if len(seen) > 1 and ActionType.CASH_DIVIDEND in seen:
            raise ValueError(
                f"{action.instrument} has a dividend and a split or bonus on {action.ex_date}. "
                "The records don't say if the dividend is per old or per new share."
            )
    return multiple, dividend


def _scaled(bar: TimeBar, factor: Fraction, multiple: Fraction) -> TimeBar:
    if factor == multiple == 1:
        return bar
    return replace(
        bar,
        open=_decimal(Fraction(bar.open) * factor, 4),
        high=_decimal(Fraction(bar.high) * factor, 4),
        low=_decimal(Fraction(bar.low) * factor, 4),
        close=_decimal(Fraction(bar.close) * factor, 4),
        volume=round(bar.volume * multiple),
    )


def finished_at(bar: TimeBar) -> datetime:
    """When a bar's numbers stop changing: its length after its start, or the day's end."""
    day = bar.start.astimezone(IST).date()
    close = AUCTION_END if day >= CLOSING_AUCTION_FROM else CLOSE
    day_end = datetime.combine(day, close, IST)
    if bar.interval == "1d":
        return day_end
    unit = {"m": 1, "h": 60}.get(bar.interval[-1])
    if unit is None or not bar.interval[:-1].isdigit():
        raise ValueError(f"Unknown bar interval {bar.interval!r}.")
    return min(bar.start + timedelta(minutes=unit * int(bar.interval[:-1])), day_end)


def _check_bars(bars: Sequence[TimeBar], as_of: datetime) -> None:
    for bar in bars:
        _need_zone("bar.start", bar.start)
        if bar.start > as_of:
            raise ValueError(f"The bar of {bar.start} is after as_of, {as_of}.")
        if finished_at(bar) > as_of:
            raise ValueError(f"The bar of {bar.start} is not finished at {as_of}.")
    if len({bar.instrument for bar in bars}) > 1:
        raise ValueError("Adjust the bars of one instrument at a time.")
    if len({bar.interval for bar in bars}) > 1:
        raise ValueError("Adjust the bars of one interval at a time.")
    if len({bar.start for bar in bars}) < len(bars):
        raise ValueError("Two bars have the same start. Keep the newest revision.")


def _as_text(action: CorporateAction) -> str:
    """One line that is equal for equal actions: 5 and 5.00, or one moment in two zones."""
    amount = None if action.amount is None else str(Fraction(action.amount))
    return json.dumps(
        [
            action.instrument,
            action.type.value,
            action.ex_date.isoformat(),
            action.record_date and action.record_date.isoformat(),
            action.ratio,
            amount,
            action.announced_at.astimezone(UTC).isoformat(),
            action.available_at.astimezone(UTC).isoformat(),
            action.source,
        ]
    )


def _decimal(value: Fraction, places: int) -> Decimal:
    """Rounded once, half to even like ``types.price``."""
    return Decimal(round(value * 10**places)).scaleb(-places)


def _is_day(value: object) -> bool:
    return isinstance(value, date) and not isinstance(value, datetime)


def _need_zone(name: str, value: datetime) -> None:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{name} must be a datetime with a time zone, not {value!r}.")


def _need_positive(name: str, value: Decimal) -> None:
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise ValueError(f"{name} must be a Decimal above 0, not {value!r}.")
