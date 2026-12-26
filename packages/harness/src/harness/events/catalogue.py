"""Every event and what it carries.

A new optional field keeps the version. Any other change needs a new class with a ``.v2`` name, and
both are sent until every consumer reads the new one.

Imports only ``harness.domain``: orders, the ledger and risk import events, not the other way round.
Reason codes and actor kinds are open text here, so a new one doesn't need a new version.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any, ClassVar, Literal, Self, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import from_json

from harness.domain import (
    RUPEES,
    Bar,
    InstrumentId,
    Money,
    Price,
    Quality,
    Quantity,
    Quote,
    Side,
    UtcTime,
)
from harness.events.envelope import EventEnvelope, Payload

OrderType = Literal["MARKET", "LIMIT", "SL", "SL-M"]
TradingState = Literal["ACTIVE", "REDUCING", "HALTED"]

# --- orders: the stream is the account --------------------------------------------------------


class _OrderEvent(Payload):
    order_id: str = Field(min_length=1)


class _OrderStopped(_OrderEvent):
    reason_code: str = Field(min_length=1)
    """A stable name, such as ``MAX_ORDER_VALUE``."""
    reason: str
    """A sentence for people."""


class _Fill(_OrderEvent):
    fill_id: str = Field(min_length=1)
    """The same fill always has the same id, so booking it twice can be noticed."""
    instrument_id: InstrumentId
    side: Side
    quantity: Quantity
    """Shares in this fill."""
    currency: str = RUPEES
    """Of ``price`` and ``charges``."""
    price: Price
    charges: Money
    filled_quantity: Quantity
    """Shares filled so far, with this fill."""


class OrderInitialized(_OrderEvent):
    event_type: ClassVar[str] = "order.initialized.v1"

    instrument_id: InstrumentId
    side: Side
    quantity: Quantity
    order_type: OrderType
    currency: str = RUPEES
    price: Price | None = None
    trigger_price: Price | None = None
    client_order_id: str | None = None
    strategy_id: str | None = None
    limits_version: int = Field(ge=1)


class OrderDenied(_OrderStopped):
    """Refused by our own checks. It never reached the venue."""

    event_type: ClassVar[str] = "order.denied.v1"


class OrderSubmitted(_OrderEvent):
    event_type: ClassVar[str] = "order.submitted.v1"


class OrderAccepted(_OrderEvent):
    event_type: ClassVar[str] = "order.accepted.v1"


class OrderTriggered(_OrderEvent):
    """The trigger price traded, so an SL or SL-M order is now a limit or market order."""

    event_type: ClassVar[str] = "order.triggered.v1"


class OrderModified(_OrderEvent):
    """A person changed a waiting order. It has the values of the order as it is now."""

    event_type: ClassVar[str] = "order.modified.v1"

    quantity: Quantity
    """Shares in all, with those already filled."""
    currency: str = RUPEES
    price: Price | None = None
    trigger_price: Price | None = None
    limits_version: int = Field(ge=1)


class OrderPartiallyFilled(_Fill):
    event_type: ClassVar[str] = "order.partially_filled.v1"

    remaining_quantity: Quantity


class OrderFilled(_Fill):
    """The fill that completes the order."""

    event_type: ClassVar[str] = "order.filled.v1"


class OrderCancelPending(_OrderStopped):
    """A cancel was asked for. The order can still fill."""

    event_type: ClassVar[str] = "order.cancel_pending.v1"


class OrderCanceled(_OrderStopped):
    event_type: ClassVar[str] = "order.canceled.v1"


class OrderRejected(_OrderStopped):
    """Refused by the venue."""

    event_type: ClassVar[str] = "order.rejected.v1"


class OrderExpired(_OrderEvent):
    event_type: ClassVar[str] = "order.expired.v1"


class OrderUnknown(_OrderEvent):
    """The outcome isn't proven. Reconcile the order; never send it again."""

    event_type: ClassVar[str] = "order.unknown.v1"

    reason: str


# --- the account: the stream is the account ---------------------------------------------------


class LedgerLine(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    account: str = Field(min_length=1)
    """``cash``, ``charges`` or ``securities:NSE:RELIANCE``, for example."""
    currency: str = RUPEES
    """The same in every line of an entry."""
    amount: Money
    """A debit is positive and a credit negative."""


class LedgerPosted(Payload):
    event_type: ClassVar[str] = "ledger.posted.v1"

    entry_id: UUID
    source_event_id: UUID | None = None
    """The fill's event. None when a person posted a correction."""
    lines: tuple[LedgerLine, ...] = Field(min_length=2)
    reason: str | None = None

    @model_validator(mode="after")
    def _balanced(self) -> Self:
        if sum(line.amount for line in self.lines) != 0:
            raise ValueError("the lines of a ledger entry sum to zero")
        return self


class PositionChanged(Payload):
    """The holding after the change."""

    event_type: ClassVar[str] = "position.changed.v1"

    instrument_id: InstrumentId
    quantity: Quantity
    sellable_quantity: Quantity
    """Without the shares bought today, which can't be sold until the next session."""
    currency: str = RUPEES
    cost: Money
    """What the shares held cost in all, without charges."""


class EventActor(BaseModel):
    """Who did it."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    kind: str = Field(min_length=1)
    """``PERSON``, ``AGENT``, ``SYSTEM`` or ``RULE``, for example."""
    id: str = Field(min_length=1)


class _ByActor(Payload):
    actor: EventActor
    reason: str = Field(min_length=1)


class TradingStateChanged(_ByActor):
    event_type: ClassVar[str] = "trading_state.changed.v1"

    before: TradingState
    after: TradingState


class LimitChange(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    limit: str = Field(min_length=1)
    """The setting's name, such as ``max_order_value``."""
    before: str | None
    after: str | None
    """Text, so that rupees stay exact. None when the limit isn't set."""


class LimitsChanged(_ByActor):
    event_type: ClassVar[str] = "limits.changed.v1"

    version: int = Field(ge=1)
    """The number of the new limits."""
    changes: tuple[LimitChange, ...] = Field(min_length=1)


class SessionStarted(Payload):
    """The account moved to a new trading day."""

    event_type: ClassVar[str] = "session.started.v1"

    session: date
    equity: Money
    day_start_equity: Money
    peak_equity: Money


class StrategyPaused(Payload):
    """A strategy used up its automatic fills. A person must let it go on."""

    event_type: ClassVar[str] = "strategy.paused.v1"

    strategy_id: str = Field(min_length=1)
    fills: int = Field(ge=0)


class StrategyResumed(_ByActor):
    event_type: ClassVar[str] = "strategy.resumed.v1"

    strategy_id: str = Field(min_length=1)


class SharesSplit(Payload):
    """A split or bonus changed the shares held."""

    event_type: ClassVar[str] = "shares.split.v1"

    instrument_id: InstrumentId
    ratio: str = Field(min_length=1)
    """New shares for old, such as ``2`` or ``4/3``."""
    shares: int
    """How many shares were added, or removed when negative."""


class BooksRebuilt(_ByActor):
    """A person replaced the stored cash and holdings with the ledger's."""

    event_type: ClassVar[str] = "books.rebuilt.v1"

    differences: tuple[str, ...]


class AccountReset(_ByActor):
    """A person started the practice account again. What came before stays on the stream."""

    event_type: ClassVar[str] = "account.reset.v1"

    starting_cash: Money
    equity_before: Money


# --- the market: the stream is the instrument, or the provider for the whole feed -------------


class QuoteUpdated(Quote, Payload):
    model_config = ConfigDict(frozen=True, extra="ignore")
    event_type: ClassVar[str] = "quote.updated.v1"


class BarClosed(Bar, Payload):
    model_config = ConfigDict(frozen=True, extra="ignore")
    event_type: ClassVar[str] = "bar.closed.v1"

    quality: Quality


class BarCorrected(Bar, Payload):
    """A bar that changed after it closed. The whole bar, which replaces the earlier one."""

    model_config = ConfigDict(frozen=True, extra="ignore")
    event_type: ClassVar[str] = "bar.corrected.v1"

    quality: Quality
    revision: int = Field(ge=1)
    """How many times this bar has been corrected."""


class _FeedHealth(Payload):
    provider: str = Field(min_length=1)
    stale_instruments: int = Field(ge=0)
    active_instruments: int = Field(ge=0)


class FeedStale(_FeedHealth):
    event_type: ClassVar[str] = "feed.stale.v1"


class FeedRecovered(_FeedHealth):
    event_type: ClassVar[str] = "feed.recovered.v1"


# --- background work: the stream is the forecast, alert rule, run or job ----------------------


class ForecastCreated(Payload):
    event_type: ClassVar[str] = "forecast.created.v1"

    forecast_id: str = Field(min_length=1)
    instrument_id: InstrumentId
    model_version: str = Field(min_length=1)
    data_as_of: UtcTime
    horizon_sessions: int = Field(ge=1)
    reference_price: Price
    direction: Literal["bullish", "bearish", "neutral"]
    probability: float = Field(ge=0, le=1)
    """The chance that the return is above ``threshold_return``, whatever the direction."""
    threshold_return: float
    decision: Literal["accepted", "rejected"]
    is_sample: bool


class AlertRaised(Payload):
    event_type: ClassVar[str] = "alert.raised.v1"

    alert_id: str = Field(min_length=1)
    rule_id: str = Field(min_length=1)
    instrument_id: InstrumentId | None = None
    severity: Literal["info", "warning", "critical"]
    title: str = Field(min_length=1)
    body: str
    """May quote outside text, so treat it as untrusted."""
    is_sample: bool


class ResearchFinished(Payload):
    """A research run reached its end. The report is read from the API, not from the event."""

    event_type: ClassVar[str] = "research.finished.v1"

    run_id: str = Field(min_length=1)
    instrument_id: InstrumentId
    status: Literal["done", "failed", "cancelled"]


class JobFailed(Payload):
    event_type: ClassVar[str] = "job.failed.v1"

    job_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    will_retry: bool
    error: str
    """What went wrong, without keys or personal data."""


EVENTS: Mapping[str, type[Payload]] = {
    payload.event_type: payload
    for payload in (
        OrderInitialized,
        OrderDenied,
        OrderSubmitted,
        OrderAccepted,
        OrderTriggered,
        OrderModified,
        OrderPartiallyFilled,
        OrderFilled,
        OrderCancelPending,
        OrderCanceled,
        OrderRejected,
        OrderExpired,
        OrderUnknown,
        LedgerPosted,
        PositionChanged,
        TradingStateChanged,
        LimitsChanged,
        SessionStarted,
        StrategyPaused,
        StrategyResumed,
        SharesSplit,
        BooksRebuilt,
        AccountReset,
        QuoteUpdated,
        BarClosed,
        BarCorrected,
        FeedStale,
        FeedRecovered,
        ForecastCreated,
        AlertRaised,
        ResearchFinished,
        JobFailed,
    )
}


class UnknownEventError(LookupError):
    """No event has this type here. A newer sender may know it, so skip it or keep it."""


def envelope_type(payload: type[Payload]) -> type[EventEnvelope[Any]]:
    """``EventEnvelope[payload]`` for a payload class known only at run time."""
    return cast(type[EventEnvelope[Any]], cast(Any, EventEnvelope)[payload])


def parse(data: str | bytes | Mapping[str, Any]) -> EventEnvelope[Any]:
    """Read an event that arrived, with the payload its type names.

    Raises :class:`UnknownEventError` for a type that isn't in :data:`EVENTS`, and ``ValueError``
    for anything malformed.
    """
    fields = data if isinstance(data, Mapping) else from_json(data)
    if not isinstance(fields, Mapping) or not isinstance(kind := fields.get("type"), str):
        raise ValueError("an event is an object with a type")
    if (payload := EVENTS.get(kind)) is None:
        raise UnknownEventError(kind)
    return envelope_type(payload).model_validate(fields)


__all__ = [
    "EVENTS",
    "AccountReset",
    "AlertRaised",
    "BarClosed",
    "BarCorrected",
    "BooksRebuilt",
    "EventActor",
    "FeedRecovered",
    "FeedStale",
    "ForecastCreated",
    "JobFailed",
    "LedgerLine",
    "LedgerPosted",
    "LimitChange",
    "LimitsChanged",
    "OrderAccepted",
    "OrderCancelPending",
    "OrderCanceled",
    "OrderDenied",
    "OrderExpired",
    "OrderFilled",
    "OrderInitialized",
    "OrderModified",
    "OrderPartiallyFilled",
    "OrderRejected",
    "OrderSubmitted",
    "OrderTriggered",
    "OrderUnknown",
    "PositionChanged",
    "QuoteUpdated",
    "ResearchFinished",
    "SessionStarted",
    "SharesSplit",
    "StrategyPaused",
    "StrategyResumed",
    "TradingStateChanged",
    "UnknownEventError",
    "envelope_type",
    "parse",
]
