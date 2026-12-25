"""One made-up example of every event, for tests here and in other packages.

The account's events tell one story: 100 shares of RELIANCE bought in two fills, then other orders.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from harness.domain import HeldId, InstrumentId, Money, Price, Quality, Quantity
from harness.events import catalogue as c
from harness.events.envelope import EventEnvelope, Payload, Producer

_START = datetime(2026, 12, 22, 4, 31, tzinfo=UTC)
_ACCOUNT = "paper-main"
_RELIANCE = InstrumentId("NSE:RELIANCE")
_HELD = HeldId("NSE:RELIANCE")
_BAR = _START - timedelta(minutes=1)


def _id(name: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"trading-harness/example/{name}")


_STORY: tuple[tuple[Producer, str, Payload], ...] = (
    (
        "core",
        _ACCOUNT,
        c.OrderInitialized(
            order_id="paper-1",
            instrument_id=_HELD,
            side="BUY",
            quantity=Quantity(100),
            order_type="LIMIT",
            price=Price("1500.00"),
            client_order_id="ticket-1",
            limits_version=1,
        ),
    ),
    ("core", _ACCOUNT, c.OrderSubmitted(order_id="paper-1")),
    ("core", _ACCOUNT, c.OrderAccepted(order_id="paper-1")),
    (
        "core",
        _ACCOUNT,
        c.OrderPartiallyFilled(
            order_id="paper-1",
            fill_id="fill-1",
            instrument_id=_HELD,
            side="BUY",
            quantity=Quantity(40),
            price=Price("1499.50"),
            charges=Money("71.23"),
            filled_quantity=Quantity(40),
            remaining_quantity=Quantity(60),
        ),
    ),
    (
        "core",
        _ACCOUNT,
        c.OrderFilled(
            order_id="paper-1",
            fill_id="fill-2",
            instrument_id=_HELD,
            side="BUY",
            quantity=Quantity(60),
            price=Price("1500.00"),
            charges=Money("106.87"),
            filled_quantity=Quantity(100),
        ),
    ),
    (
        "core",
        _ACCOUNT,
        c.LedgerPosted(
            entry_id=_id("entry"),
            source_event_id=_id(c.OrderFilled.event_type),
            lines=(
                c.LedgerLine(account="securities:NSE:RELIANCE", amount=Money("90000.00")),
                c.LedgerLine(account="charges", amount=Money("106.87")),
                c.LedgerLine(account="cash", amount=Money("-90106.87")),
            ),
        ),
    ),
    (
        "core",
        _ACCOUNT,
        c.PositionChanged(
            instrument_id=_HELD,
            quantity=Quantity(100),
            sellable_quantity=Quantity(0),
            cost=Money("149980.00"),
        ),
    ),
    (
        "core",
        _ACCOUNT,
        c.OrderDenied(
            order_id="paper-2",
            reason_code="MAX_ORDER_VALUE",
            reason="This order is worth ₹3,00,000.00, over the limit of ₹2,00,000.00.",
        ),
    ),
    (
        "core",
        _ACCOUNT,
        c.OrderCancelPending(
            order_id="paper-3", reason_code="CANCELED_BY_USER", reason="Cancelled by you."
        ),
    ),
    (
        "core",
        _ACCOUNT,
        c.OrderCanceled(
            order_id="paper-3", reason_code="CANCELED_BY_USER", reason="Cancelled by you."
        ),
    ),
    (
        "core",
        _ACCOUNT,
        c.OrderRejected(
            order_id="paper-4", reason_code="VENUE_REFUSED", reason="The stock is suspended."
        ),
    ),
    ("core", _ACCOUNT, c.OrderExpired(order_id="paper-5")),
    (
        "core",
        _ACCOUNT,
        c.OrderUnknown(order_id="paper-6", reason="No answer from the venue in 5 seconds."),
    ),
    (
        "core",
        _ACCOUNT,
        c.LimitsChanged(
            actor=c.EventActor(kind="PERSON", id="admin"),
            reason="Smaller orders while testing.",
            version=2,
            changes=(
                c.LimitChange(limit="max_order_value", before="200000.00", after="100000.00"),
            ),
        ),
    ),
    (
        "core",
        _ACCOUNT,
        c.TradingStateChanged(
            actor=c.EventActor(kind="RULE", id="DAILY_LOSS"),
            reason="Lost ₹30,000.00 today, which is the limit.",
            before="ACTIVE",
            after="REDUCING",
        ),
    ),
    (
        "market",
        _RELIANCE,
        c.QuoteUpdated(
            instrument_id=_RELIANCE,
            last=Price("1500.05"),
            exchange_ts=_START,
            received_ts=_START + timedelta(milliseconds=120),
            sequence=1,
            provider="sample",
            quality=Quality.SIMULATED,
        ),
    ),
    (
        "market",
        _RELIANCE,
        c.BarClosed(
            instrument_id=_RELIANCE,
            interval="1m",
            start=_BAR,
            open=Price("1499.00"),
            high=Price("1500.50"),
            low=Price("1498.75"),
            close=Price("1500.00"),
            volume=Quantity(18250),
            provider="sample",
            quality=Quality.SIMULATED,
        ),
    ),
    (
        "market",
        _RELIANCE,
        c.BarCorrected(
            instrument_id=_RELIANCE,
            interval="1m",
            start=_BAR,
            open=Price("1499.00"),
            high=Price("1501.00"),
            low=Price("1498.75"),
            close=Price("1500.00"),
            volume=Quantity(18400),
            provider="sample",
            quality=Quality.SIMULATED,
            revision=1,
        ),
    ),
    (
        "market",
        "sample",
        c.FeedStale(provider="sample", stale_instruments=31, active_instruments=50),
    ),
    (
        "market",
        "sample",
        c.FeedRecovered(provider="sample", stale_instruments=2, active_instruments=50),
    ),
    (
        "worker",
        "forecast-1",
        c.ForecastCreated(
            forecast_id="forecast-1",
            instrument_id=_RELIANCE,
            model_version="momentum-1",
            data_as_of=datetime(2026, 12, 21, 10, 0, tzinfo=UTC),
            horizon_sessions=5,
            reference_price=Price("1492.30"),
            direction="bullish",
            probability=0.58,
            threshold_return=0.0,
            decision="accepted",
            is_sample=True,
        ),
    ),
    (
        "worker",
        "rule-1",
        c.AlertRaised(
            alert_id="alert-1",
            rule_id="rule-1",
            instrument_id=_RELIANCE,
            severity="warning",
            title="RELIANCE crossed ₹1,500.00",
            body="The last price is ₹1,500.05.",
            is_sample=True,
        ),
    ),
    (
        "worker",
        "run-1",
        c.ResearchFinished(run_id="run-1", instrument_id=_RELIANCE, status="done"),
    ),
    (
        "worker",
        "job-1",
        c.JobFailed(
            job_id="job-1",
            kind="daily_prices",
            attempt=2,
            will_retry=True,
            error="The price source timed out after 10 seconds.",
        ),
    ),
    # Added later, so at the end: the numbers and times of the ones above stay the same.
    ("core", _ACCOUNT, c.OrderTriggered(order_id="paper-7")),
    (
        "core",
        _ACCOUNT,
        c.SessionStarted(
            session=date(2026, 12, 23),
            equity=Money("1000250.00"),
            day_start_equity=Money("1000100.00"),
            peak_equity=Money("1000250.00"),
        ),
    ),
    ("core", _ACCOUNT, c.StrategyPaused(strategy_id="momentum", fills=20)),
    (
        "core",
        _ACCOUNT,
        c.StrategyResumed(
            actor=c.EventActor(kind="PERSON", id="admin"),
            reason="Checked its fills.",
            strategy_id="momentum",
        ),
    ),
    ("core", _ACCOUNT, c.SharesSplit(instrument_id=_HELD, ratio="2", shares=100)),
    (
        "core",
        _ACCOUNT,
        c.BooksRebuilt(
            actor=c.EventActor(kind="PERSON", id="admin"),
            reason="The stored cash was wrong.",
            differences=("cash should be 850063.77, but is 5.00",),
        ),
    ),
    (
        "core",
        _ACCOUNT,
        c.OrderModified(
            order_id="paper-7",
            quantity=Quantity(50),
            price=Price("1495.00"),
            limits_version=2,
        ),
    ),
    (
        "core",
        _ACCOUNT,
        c.AccountReset(
            actor=c.EventActor(kind="PERSON", id="admin"),
            reason="Start again for the new quarter.",
            starting_cash=Money("500000.00"),
            equity_before=Money("1000250.00"),
        ),
    ),
)


def _envelopes() -> dict[str, EventEnvelope[Any]]:
    sequences: Counter[str] = Counter()
    made: dict[str, EventEnvelope[Any]] = {}
    for step, (producer, stream_key, payload) in enumerate(_STORY):
        sequences[stream_key] += 1
        made[payload.event_type] = c.envelope_type(type(payload))(
            event_id=_id(payload.event_type),
            type=payload.event_type,
            occurred_at=_START + timedelta(seconds=step),
            producer=producer,
            stream_key=stream_key,
            sequence=sequences[stream_key],
            trace_id="example-trace",
            payload=payload,
        )
    return made


EXAMPLES: Mapping[str, EventEnvelope[Any]] = _envelopes()
"""By type, such as ``EXAMPLES["order.accepted.v1"]``."""

__all__ = ["EXAMPLES"]
