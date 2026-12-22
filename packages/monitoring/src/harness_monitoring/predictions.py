"""Turns a forecast of ``packages/prediction`` into a ``ForecastRecord``.

The two packages may not import each other, so this reads the forecast's JSON form
(``forecast.model_dump(mode="json")``).
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from .calendar import TradingCalendar
from .forecasts.models import (
    AdverseMove,
    ContraryEvent,
    Decision,
    Direction,
    ForecastRecord,
    Thesis,
    Touch,
)


class _Spec(BaseModel):
    horizon: int
    target: float
    loss: float


class _Forecast(BaseModel):
    """The fields that are used. Others are ignored, so the prediction package can add some."""

    model_config = ConfigDict(protected_namespaces=())

    forecast_id: str
    instrument_id: str
    as_of_session: date
    created_at: datetime
    is_backfill: bool
    spec: _Spec
    expected_return: float
    prob_positive: float
    prob_target: float
    prob_loss: float
    round_trip_cost: float
    reference_close: float
    regime: str
    model_id: str
    data_kind: str


def forecast_from_prediction(
    data: dict[str, object], calendar: TradingCalendar, *, rejection_reason: str | None
) -> ForecastRecord:
    """``rejection_reason`` is the ranking limit that removed the stock, or None if it was ranked.

    A backfilled forecast is refused: it was made when part of its outcome was already known.
    """
    f = _Forecast.model_validate(data)
    if f.is_backfill:
        raise ValueError("a backfilled forecast can't go into the track record")
    session = calendar.session(f.as_of_session)
    if session is None:
        raise ValueError(f"{f.as_of_session} is not a trading session")
    direction = Direction.BULLISH if f.expected_return >= 0 else Direction.BEARISH
    return ForecastRecord(
        forecast_id=f.forecast_id,
        instrument_id=f.instrument_id,
        model_version=f.model_id,
        made_at=f.created_at,
        data_as_of=min(session.close, f.created_at),
        base_day=f.as_of_session,
        horizon_sessions=f.spec.horizon,
        reference_price=Decimal(str(f.reference_close)),
        direction=direction,
        probability=f.prob_positive,
        expected_return=f.expected_return,
        entry="next_open",
        target=Touch(move=f.spec.target, probability=f.prob_target),
        loss=Touch(move=f.spec.loss, probability=f.prob_loss),
        decision=Decision.REJECTED if rejection_reason else Decision.ACCEPTED,
        rejection_reasons=(rejection_reason,) if rejection_reason else (),
        regime=f.regime,
        cost_bps=f.round_trip_cost * 10_000,
        thesis=Thesis(
            summary=f"Model {f.model_id} expects {f.expected_return:+.1%} in"
            f" {f.spec.horizon} sessions, with a {f.prob_positive:.0%} chance of a gain.",
            conditions=(
                AdverseMove(pct=f.spec.loss * 100),
                ContraryEvent(min_severity=0.7, min_impact=0.5),
            ),
        ),
        is_sample=f.data_kind != "real",
    )
