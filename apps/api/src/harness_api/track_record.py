"""What happened after a model's forecasts: how often it was right, and whether its chances fit.

Results are worked out from the prices each time and not stored, so a corrected price corrects the
record too. They follow the rules that the models are trained on (``harness_prediction.labels``):
bought at the next open, sold at the close of the target day.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from types import ModuleType
from typing import Any

import pandas as pd
import structlog
from harness.calendar import CalendarGap, SessionCalendar
from harness.market import FIELDS, MarketDataProvider, UnknownSymbol
from harness_market.session import EXTRA_HOLIDAYS
from harness_monitoring.forecasts.scorecard import reliability_bins, wilson_interval

from harness_api.http import ApiError
from harness_api.schemas import CalibrationGroup, TrackRecord

log = structlog.get_logger("harness_api.track_record")

NEEDED = 100
"""With fewer finished forecasts the record is too short to say anything about the model."""


@dataclass(frozen=True, slots=True)
class Saved:
    """The part of a saved forecast that its result is judged on."""

    id: str
    instrument_id: str
    base_day: date
    target_day: date
    late: bool
    probability: float
    horizon: int
    target: float
    loss: float


def prediction() -> ModuleType:
    """The forecast package. Loaded late: it takes a second, and on a Mac it needs a library that
    may be missing. The rest of the app must start without it."""
    try:
        import harness_prediction
        import harness_prediction.adapters
        import harness_prediction.labels
    except (ImportError, OSError) as error:
        log.error("prediction_package_missing", error=str(error))
        raise ApiError(
            503, "unavailable", "Forecasts can't be read here: a library is missing. See the log."
        ) from error
    return harness_prediction


def was_right(probability: float, actual_return: float) -> bool:
    return (probability >= 0.5) == (actual_return > 0)


def results(saved: Sequence[Saved], provider: MarketDataProvider) -> dict[str, float]:
    """The return after each forecast of one model, by id. One without a result is left out.

    Blocks: call it in a thread.
    """
    last = provider.last_session()
    due = [s for s in saved if s.target_day <= last]
    if not due:
        return {}
    package = prediction()
    try:
        data = _market(package, due, provider, last)
    except (ValueError, CalendarGap) as error:  # DataQualityError is a ValueError
        log.warning("forecast_results_unavailable", reason=str(error))
        return {}
    traded, sessions = set(data.members["instrument_id"]), set(data.sessions)
    known = [s for s in due if s.instrument_id in traded and pd.Timestamp(s.base_day) in sessions]
    if not known:
        return {}
    keys = pd.DataFrame(
        {
            "instrument_id": [s.instrument_id for s in known],
            "session": pd.DatetimeIndex([s.base_day for s in known]),
        }
    )
    spec = package.ForecastSpec(
        horizon=known[0].horizon, target=known[0].target, loss=known[0].loss
    )
    returns = package.labels.build_labels(data, keys, spec)["ret"]
    return {s.id: float(r) for s, r in zip(known, returns, strict=True) if pd.notna(r)}


def _market(
    package: ModuleType, due: Sequence[Saved], provider: MarketDataProvider, last: date
) -> Any:
    listed = {i.symbol for i in provider.instruments()}
    forecast = {s.instrument_id.partition(":")[2] for s in due}
    start = min(s.base_day for s in due)
    try:
        panel = provider.panel(sorted(listed | forecast), start, last)
    except UnknownSymbol:  # its prices are gone, so its forecasts have no result
        panel = provider.panel(sorted(listed), start, last)
    traded = panel["close"].notna().any()
    shown = traded.index[traded]
    meta = provider.meta()
    # Sample prices have a session on each day they show. Real ones may lack a day, and that is an
    # error to find here.
    calendar = None if meta.synthetic else SessionCalendar(EXTRA_HOLIDAYS).sessions(start, last)
    return package.adapters.market_data_from_panel(
        {name: panel[name][shown] for name in FIELDS},
        source=meta.source,
        synthetic=meta.synthetic,
        adjusted=meta.adjusted,
        calendar=calendar,
        # A stock that stopped trading stays in, and its forecasts count as without a result.
        suspended=frozenset(f"NSE:{symbol}" for symbol in shown),
    )


def summarise(saved: Sequence[Saved], found: Mapping[str, float], last: date) -> TrackRecord:
    """``found`` holds the results, and ``last`` is the newest session with prices."""
    on_time = [s for s in saved if not s.late]
    finished = [s for s in on_time if s.id in found]
    gains = [found[s.id] > 0 for s in finished]
    right = sum(was_right(s.probability, found[s.id]) for s in finished)
    count = len(finished)
    waiting = sum(s.target_day > last for s in on_time)
    groups = []
    for group in reliability_bins([s.probability for s in finished], gains):
        interval = wilson_interval(round(group.event_rate * group.n), group.n)
        if interval is None:
            continue
        groups.append(
            CalibrationGroup(
                low=group.lower,
                high=group.upper,
                forecasts=group.n,
                mean_probability=group.mean_probability,
                gain_share=group.event_rate,
                gain_low=interval.low,
                gain_high=interval.high,
            )
        )
    return TrackRecord(
        finished=count,
        right=right,
        right_share=right / count if count else None,
        gain_share=sum(gains) / count if count else None,
        sessions=len({s.target_day for s in finished}),
        since=min((s.base_day for s in finished), default=None),
        needed=NEEDED,
        enough=count >= NEEDED,
        waiting=waiting,
        without_result=len(on_time) - count - waiting,
        late=len(saved) - len(on_time),
        calibration=groups,
    )
