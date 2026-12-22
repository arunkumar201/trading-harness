"""What a forecast is, and what an outcome is.

A forecast states one exact event, ``forward return > threshold_return``, and the probability of
it. Without an exact event, "70 percent sure" can't be checked. All returns, bands and thresholds
are fractions (0.02 is 2 percent); only ``AdverseMove.pct`` is in percent.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from ..chain import canonical_json


def _plain(value: Decimal) -> Decimal:
    """100.0 and 100.00 are the same price, so they must hash the same."""
    return Decimal(format(value.normalize(), "f"))


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


Price = Annotated[Decimal, Field(gt=0, max_digits=24), AfterValidator(_plain)]
UtcDatetime = Annotated[AwareDatetime, AfterValidator(_utc)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Unit = Annotated[float, Field(ge=0, le=1)]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Direction(StrEnum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"


class Decision(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class PriceBreak(_Frozen):
    """Broken when the price trades strictly beyond ``level``."""

    kind: Literal["price_break"] = "price_break"
    side: Literal["below", "above"]
    level: Price


class AdverseMove(_Frozen):
    """Broken when the price moves ``pct`` percent or more against the direction.

    It is measured from the reference price. For a neutral forecast a move either way counts.
    """

    kind: Literal["adverse_move"] = "adverse_move"
    pct: float = Field(gt=0, lt=100)


class ContraryEvent(_Frozen):
    """Triggered by an event on the instrument that points against the direction.

    For a neutral forecast, strong impact either way is contrary.
    """

    kind: Literal["contrary_event"] = "contrary_event"
    min_severity: Unit
    min_impact: Unit
    kinds: tuple[Text, ...] | None = None
    """Event kinds that count. None means all."""


Condition = Annotated[PriceBreak | AdverseMove | ContraryEvent, Field(discriminator="kind")]


class Thesis(_Frozen):
    summary: Text
    evidence_ids: tuple[Text, ...] = ()
    conditions: tuple[Condition, ...] = ()
    """What would prove the thesis wrong."""


class Touch(_Frozen):
    """The chance that the price touches a level at any time before the exit."""

    move: float = Field(gt=0, lt=5)
    """Distance from the entry price as a positive fraction: up for a target, down for a loss."""
    probability: Unit


class ForecastRecord(_Frozen):
    forecast_id: Text
    instrument_id: Text
    model_version: Text
    made_at: UtcDatetime
    data_as_of: UtcDatetime
    base_day: date
    """The session whose close (or price during the session) the forecast starts from."""
    horizon_sessions: int = Field(ge=1)
    reference_price: Price
    direction: Direction
    probability: Unit
    """P(forward return > ``threshold_return``), whatever the direction. So a confident bearish
    forecast has a low probability here."""
    threshold_return: float = Field(default=0.0, gt=-1)
    neutral_band: float = Field(default=0.0, ge=0)
    """A neutral forecast is a hit when the absolute return is at most this."""
    expected_return: float | None = None
    decision: Decision
    rejection_reasons: tuple[Text, ...] = ()
    entry: Literal["reference", "next_open"] = "reference"
    """Where the return is measured from: the base session, or the open of the session after it.
    With ``next_open``, a stock that can't be bought at that open has no result, and one that
    can't be sold at the target close is measured at the first close where it can."""
    target: Touch | None = None
    loss: Touch | None = None
    regime: Text = "unknown"
    cost_bps: float = Field(ge=0)
    """Round-trip cost, taken once from the directional return."""
    thesis: Thesis
    is_sample: bool

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.data_as_of > self.made_at:
            raise ValueError("data_as_of is after made_at")
        if (self.decision is Decision.REJECTED) != bool(self.rejection_reasons):
            raise ValueError("rejection_reasons go with a rejected forecast, and only with one")
        for condition in self.thesis.conditions:
            if isinstance(condition, PriceBreak) and _already_broken(
                condition, self.reference_price
            ):
                raise ValueError("a price_break condition is already true at the reference price")
        return self

    def canonical_payload(self) -> str:
        """The exact text that is stored and hashed."""
        return canonical_json(self.model_dump(mode="json"))


def _already_broken(condition: PriceBreak, price: Decimal) -> bool:
    return price < condition.level if condition.side == "below" else price > condition.level


class EntryBasis(StrEnum):
    """Where the entry price came from. See ``outcomes`` for the rules."""

    BASE_CLOSE = "base_close"
    REFERENCE_PRICE = "reference_price"
    REFERENCE_PRICE_ASSUMED = "reference_price_assumed"
    BASE_CLOSE_FALLBACK = "base_close_fallback"
    NEXT_OPEN = "next_open"

    @property
    def approximate(self) -> bool:
        return self in (EntryBasis.REFERENCE_PRICE_ASSUMED, EntryBasis.BASE_CLOSE_FALLBACK)


class Measurement(_Frozen):
    """The numbers of a scored forecast."""

    entry_price: Decimal
    exit_price: Decimal
    entry_basis: EntryBasis
    reference_gap: float
    """Reference price against the history's base close. Large when a split was adjusted for."""
    actual_return: float
    net_return: float | None
    """Return in the forecast's direction after costs. None for a neutral forecast."""
    hit: bool
    event_happened: bool
    max_adverse: float | None
    """Worst move against the direction, zero or negative. None for a neutral forecast."""
    max_favourable: float | None
    """Best move in the direction, zero or positive. None for a neutral forecast."""
    target_touched: bool | None = None
    loss_touched: bool | None = None
    """None when the forecast gave no chance for it."""
    exit_day: date
    """Later than the target day when the stock couldn't be sold on it."""
    missing_days: int
    """Sessions after the base day without a bar. The two extremes above may miss them."""
    history_source: str
    history_adjusted: bool
    is_sample: bool


class Outcome(_Frozen):
    forecast_id: str
    revision: int = Field(ge=1)
    evaluated_at: UtcDatetime
    status: Literal["scored", "unresolved"]
    reason: str | None = None
    """Why it could not be scored."""
    measurement: Measurement | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        scored = self.status == "scored"
        if scored != (self.measurement is not None) or scored != (self.reason is None):
            raise ValueError("a scored outcome has a measurement; an unresolved one has a reason")
        return self
