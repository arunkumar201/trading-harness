from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from harness_prediction.ranking import failed_limits, rank, select
from harness_prediction.types import (
    DataKind,
    Forecast,
    ForecastSpec,
    ModelStatus,
    RankingPolicy,
)

SPEC = ForecastSpec(horizon=5, target=0.03, loss=0.03)


def make(symbol, ret, prob, *, status=ModelStatus.APPROVED, **changes):
    values = {
        "forecast_id": f"fc_{symbol}",
        "instrument_id": f"NSE:{symbol}",
        "as_of_session": date(2026, 12, 21),
        "created_at": datetime(2026, 12, 21, 12, tzinfo=UTC),
        "is_backfill": False,
        "spec": SPEC,
        "expected_return": ret,
        "prob_positive": prob,
        "prob_target": 0.4,
        "prob_loss": 0.3,
        "round_trip_cost": 0.004,
        "reference_close": 100.0,
        "median_turnover": 1e9,
        "daily_volatility": 0.02,
        "regime": "up_calm",
        "model_id": "m1",
        "model_status": status,
        "data_kind": DataKind.REAL,
        "data_fingerprint": "f",
    }
    return Forecast(**(values | changes))


def names(side):
    return [s.forecast.instrument_id[4:] for s in side]


def test_order_and_limits():
    got = rank(
        [
            make("GOOD", 0.02, 0.6),
            make("BEST", 0.04, 0.6),
            make("COSTLY", 0.02, 0.6, round_trip_cost=0.03),
            make("UNSURE", 0.02, 0.5),
            make("RISKY", 0.02, 0.6, prob_loss=0.9),
            make("THIN", 0.09, 0.9, median_turnover=100.0),
            make("WEAK", -0.02, 0.4),
            make("WORST", -0.04, 0.3),
            make("MIXED", -0.02, 0.6),
        ],
        SPEC,
        RankingPolicy(),
    )
    assert names(got.bullish) == ["BEST", "GOOD"]
    assert names(got.bearish) == ["WORST", "WEAK"]
    assert got.rejected == {
        "return_too_small_after_costs": 1,
        "direction_unclear": 2,
        "loss_risk_too_high": 1,
        "low_liquidity": 1,
    }
    assert "short" in got.note


def test_zero_stocks_is_a_valid_answer():
    got = rank([make("A", 0.001, 0.51), make("B", -0.001, 0.49)], SPEC, RankingPolicy())
    assert got.bullish == got.bearish == ()
    assert got.note == "No stock passed the limits for this session."
    assert rank([], SPEC, RankingPolicy()).considered == 0


def test_unapproved_model_ranks_nothing_unless_asked():
    rows = [make("A", 0.04, 0.7, status=ModelStatus.EXPERIMENTAL)]
    assert rank(rows, SPEC, RankingPolicy()).bullish == ()
    assert len(rank(rows, SPEC, RankingPolicy(allow_experimental=True)).bullish) == 1


def test_mixed_sessions_are_refused():
    rows = [make("A", 0.04, 0.7), make("B", 0.04, 0.7, as_of_session=date(2026, 12, 18))]
    with pytest.raises(ValueError, match="one session"):
        rank(rows, SPEC, RankingPolicy())


@pytest.mark.parametrize(
    "column",
    [
        "expected_return",
        "prob_positive",
        "prob_loss",
        "cost",
        "median_turnover",
        "daily_volatility",
    ],
)
def test_a_missing_number_never_ranks_a_stock(column):
    row = {
        "expected_return": -0.05,
        "prob_positive": 0.3,
        "prob_loss": 0.3,
        "cost": 0.004,
        "median_turnover": 1e9,
        "daily_volatility": 0.02,
    }
    got = select(pd.DataFrame([row | {column: np.nan}]), SPEC, RankingPolicy()).iloc[0]
    assert (got["side"], got["failed"]) == (0, "missing_numbers")


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_a_forecast_cannot_hold_nan_or_infinity(value):
    with pytest.raises(ValidationError):
        make("A", value, 0.6)


def test_the_failed_limit_of_each_forecast():
    forecasts = [
        make("GOOD", 0.02, 0.6, status=ModelStatus.EXPERIMENTAL),
        make("COSTLY", 0.02, 0.6, round_trip_cost=0.03),
        make("THIN", 0.09, 0.9, median_turnover=100.0),
    ]
    assert failed_limits(forecasts, SPEC, RankingPolicy()) == [
        None,
        "return_too_small_after_costs",
        "low_liquidity",
    ]
    assert failed_limits([], SPEC, RankingPolicy()) == []
