from dataclasses import replace
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from harness_backtest.charges import SCHEDULES, charges_for

from harness_prediction.costs import EXCHANGE_FEES, CostSettings, round_trip_cost
from harness_prediction.evaluate import (
    block_bootstrap,
    calibration_table,
    clean_json,
    past_range,
    reliability,
)
from harness_prediction.models import (
    _FEW,
    MIN_ISOTONIC_ROWS,
    Calibrator,
    ForecastModel,
    LightGbmHead,
    LightGbmSettings,
    LinearHead,
    SeenInputs,
    fit_model,
)
from harness_prediction.types import Head


@pytest.mark.parametrize("method", ["sigmoid", "isotonic"])
def test_calibration_repairs_overconfident_probabilities(method):
    rng = np.random.default_rng(0)
    z = rng.normal(0, 0.5, 40_000)
    true = 1 / (1 + np.exp(-z))
    y = (rng.random(z.size) < true).astype(float)
    raw = 1 / (1 + np.exp(-3 * z - 0.7))
    fixed = Calibrator.fit(raw[:20_000], y[:20_000], Head.PROB_POSITIVE, method).apply(raw)
    assert reliability(raw[20_000:], y[20_000:])[0] > 0.1
    assert reliability(fixed[20_000:], y[20_000:])[0] < 0.02


def test_a_small_sample_gets_the_two_parameter_curve():
    rng = np.random.default_rng(0)
    raw = rng.uniform(0.1, 0.9, MIN_ISOTONIC_ROWS)
    y = (rng.random(raw.size) < raw).astype(float)

    def kind(rows):
        return Calibrator.fit(raw[:rows], y[:rows], Head.PROB_POSITIVE, "isotonic").kind

    assert kind(MIN_ISOTONIC_ROWS) == "isotonic"
    assert kind(MIN_ISOTONIC_ROWS - 1) == "sigmoid"


@pytest.fixture(scope="module")
def known_truth():
    """Made-up rows whose true chance is known: 20% to 80%, set by one of three features."""
    rng = np.random.default_rng(5)
    sessions, stocks = 400, 40
    calendar = pd.bdate_range("2020-01-01", periods=sessions + 1).to_numpy()
    at = np.repeat(np.arange(sessions), stocks)
    x = pd.DataFrame(rng.uniform(-1, 1, (len(at), 3)), columns=["drives", "noise", "gaps"])
    x.loc[rng.random(len(at)) < 0.1, "gaps"] = np.nan
    chance = 0.5 + 0.3 * x["drives"].to_numpy()
    y = (rng.random(len(at)) < chance).astype(float)
    labels = pd.DataFrame(
        {"ret": y / 50, "positive": y, "target_hit": y, "loss_hit": 1 - y}
        | {"label_end": calendar[at + 1]}
    )
    train = at < 250
    model = fit_model(
        lambda: LightGbmHead(LightGbmSettings(trees=60, learning_rate=0.1), 7, 1),
        x[train],
        labels[train],
        calendar[at[train]],
        calendar,
        calibration_blocks=3,
        embargo=1,
        method="sigmoid",
    )
    return model, x[~train], chance[~train], y[~train], at[~train]


def test_sixty_percent_is_right_six_times_in_ten(known_truth):
    model, x, chance, y, session = known_truth
    p = model.predict(x)[Head.PROB_POSITIVE]
    assert np.abs(p - chance).mean() < 0.05
    error, table = calibration_table(p, y, session, block=2, rounds=500, seed=0)
    assert error < 0.03
    assert len(table) == 10
    near = min(table, key=lambda row: abs(row["forecast"] - 0.6))
    assert near["actual"] == pytest.approx(0.6, abs=0.06)
    # The ranges are for 90% confidence and the model is close to the truth.
    truth = [chance[(p >= r["from"]) & (p <= r["to"])].mean() for r in table]
    held = sum(r["low"] <= t <= r["high"] for r, t in zip(table, truth, strict=True))
    assert held >= 8


def test_the_table_shows_an_overconfident_model(known_truth):
    _, _, chance, y, session = known_truth
    sure = np.clip(0.5 + 1.6 * (chance - 0.5), 0.01, 0.99)
    error, table = calibration_table(sure, y, session, block=2, rounds=500, seed=0)
    assert error > 0.05
    assert table[0]["low"] > table[0]["forecast"]
    assert table[-1]["high"] < table[-1]["forecast"]


def test_the_range_comes_from_the_group_of_the_forecast():
    table = [
        {"from": 0.2, "to": 0.4, "low": 0.25, "high": 0.35},
        {"from": 0.5, "to": 0.7, "low": 0.45, "high": 0.55},
    ]
    assert past_range(table, 0.3) == (0.25, 0.35)
    assert past_range(table, 0.45) == (0.25, 0.45)
    assert past_range(table, 0.1) == (0.1, 0.35)
    assert past_range(table, 0.7) == (0.45, 0.7)
    few = calibration_table(np.full(9, 0.5), np.ones(9), np.arange(9), block=2, rounds=9, seed=0)
    assert past_range(clean_json(few[1]), 0.5) is None


def test_the_feature_that_drives_the_chance_weighs_most(known_truth):
    model, x, chance, _, _ = known_truth
    clear = np.abs(chance - 0.5) > 0.2
    top = [found[0] for found in model.top_features(x[clear])]
    assert np.mean([f.name == "drives" for f in top]) > 0.99
    upward = np.array([f.weight > 0 for f in top])
    assert np.mean(upward == (chance[clear] > 0.5)) > 0.99
    again = ForecastModel.from_artifacts(model.artifacts())
    assert again.top_features(x) == model.top_features(x)
    assert again.seen == model.seen


def test_a_model_without_signal_names_no_features(known_truth):
    model, x, *_ = known_truth
    flat = Calibrator("sigmoid", (0.0, 0.1), ())
    model = replace(model, calibrators={**model.calibrators, Head.PROB_POSITIVE: flat})
    assert set(model.top_features(x)) == {()}


def test_an_input_far_outside_the_training_values_is_unusual():
    seen = SeenInputs.of(
        pd.DataFrame({"a": [0.0, 1.0] * 100, "b": [np.nan, 1.0] * 100, "c": [np.nan] * 200})
    )
    x = pd.DataFrame(
        {
            "a": [0.5, 1.2, 1.3, -0.3, np.nan, 0.5],
            "b": [1.0, np.nan, 1.0, 1.0, 1.0, 9.0],
            "c": [np.nan] * 6,
        }
    )
    assert seen.unusual(x) == [(), (), ("a",), ("a",), ("a",), ("b",)]


def test_calibration_never_flips_the_order():
    raw = np.linspace(0.1, 0.9, 1000)
    y = (raw < 0.5).astype(float)  # the raw score is exactly wrong
    fixed = Calibrator.fit(raw, y, Head.PROB_POSITIVE, "sigmoid").apply(raw)
    assert np.allclose(fixed, y.mean())


def test_expected_return_is_shrunk_when_the_model_knows_nothing():
    rng = np.random.default_rng(0)
    raw, y = rng.normal(0, 0.05, 50_000), rng.normal(0.01, 0.05, 50_000)
    fixed = Calibrator.fit(raw, y, Head.EXPECTED_RETURN, "sigmoid").apply(raw)
    assert fixed.std() < 0.002
    assert fixed.mean() == pytest.approx(0.01, abs=0.002)


def test_bootstrap_is_wider_for_autocorrelated_series():
    rng = np.random.default_rng(1)
    slow = np.repeat(rng.normal(size=50), 20)
    _, low1, high1 = block_bootstrap(slow, 1, 1000, 0)
    _, low40, high40 = block_bootstrap(slow, 40, 1000, 0)
    assert high40 - low40 > 2 * (high1 - low1)


def _cost(instrument, day, turnover=1e12, volatility=0.0, **settings):
    return round_trip_cost(
        pd.Series([instrument]),
        pd.Series([pd.Timestamp(day)]),
        pd.Series([turnover]),
        pd.Series([volatility]),
        CostSettings(half_spread=0, **settings),
    )[0]


def test_charges_match_a_hand_calculation():
    # 1 lakh: STT 200, stamp 15, NSE 6.14, SEBI 0.2, GST 1.1412, depository 15.34
    assert _cost("NSE:X", "2026-12-01") * 1e5 == pytest.approx(237.8212)
    # BSE: exchange fee 7.5 until the end of 2026, then 6.0
    old, new = _cost("BSE:X", "2026-12-31"), _cost("BSE:X", "2027-01-01")
    assert (old - new) * 1e5 == pytest.approx(1.5 * 1.18)


@pytest.mark.parametrize("exchange", ["NSE", "BSE"])
def test_the_exchange_fees_are_those_of_the_dated_charge_table(exchange):
    """The sourced table is in packages/backtest, which this package may not import."""
    ours = {day: fee for day, fee in EXCHANGE_FEES[exchange] if day != "1900-01-01"}
    first, *later = SCHEDULES[exchange]
    assert ours == {row.valid_from.isoformat(): float(row.exchange) for row in later}
    for row in (first, *later):
        value = Decimal(100_000)
        exact = sum(
            charges_for(row.valid_from, side, value, exchange=exchange, rounded=False).total
            for side in ("BUY", "SELL")
        )
        got = _cost(f"{exchange}:X", row.valid_from) * float(value)
        assert got == pytest.approx(float(exact), abs=1e-6)


def test_impact_grows_with_order_size_and_unknown_exchange_fails():
    small = _cost("NSE:X", "2026-12-01", turnover=1e7, volatility=0.02, depository_charge=0)
    large = _cost("NSE:X", "2026-12-01", 1e7, 0.02, depository_charge=0, order_value=1_000_000)
    assert large > small
    with pytest.raises(ValueError, match="schedule"):
        _cost("NYSE:X", "2026-12-01")


@pytest.mark.parametrize("method", ["sigmoid", "isotonic"])
def test_calibration_keeps_a_real_signal_when_the_market_drifts(method):
    """Time blocks with different base rates must not hide the order within a session."""
    rng = np.random.default_rng(0)
    sessions, stocks = 600, 40
    calendar = pd.bdate_range("2020-01-01", periods=sessions).to_numpy()
    at = np.repeat(np.arange(sessions), stocks)
    x = pd.DataFrame(rng.normal(size=(len(at), len(_FEW))), columns=list(_FEW))
    good = x["ret_5"].to_numpy() > 0
    drift = 0.1 * np.array([1, -1, 0])[at // 200]
    y = (rng.random(len(at)) < 0.5 + drift + np.where(good, 0.05, -0.05)).astype(float)
    labels = pd.DataFrame(
        {
            "ret": np.where(y > 0, 0.02, -0.02),
            "positive": y,
            "target_hit": y,
            "loss_hit": 1 - y,
            "label_end": calendar[np.minimum(at + 5, sessions - 1)],
        }
    )
    model = fit_model(
        LinearHead,
        x,
        labels,
        calendar[at],
        calendar,
        calibration_blocks=3,
        embargo=5,
        method=method,
    )
    got = model.predict(x)
    for head, true_gap in ((Head.PROB_POSITIVE, 0.1), (Head.EXPECTED_RETURN, 0.004)):
        gap = got[head][good].mean() - got[head][~good].mean()
        assert gap > 0.4 * true_gap, head  # a linear model can find 0.64 of a step


@pytest.mark.parametrize(("sessions", "block"), [(5, 10), (40, 40), (199, 10)])
def test_bootstrap_gives_no_range_with_too_little_data(sessions, block):
    """With only a few blocks the range is far too narrow, so luck would pass the checks."""
    values = np.random.default_rng(0).normal(0.01, 0.05, sessions)
    mean, low, high = block_bootstrap(values, block, 500, 0)
    assert mean == pytest.approx(values.mean())
    assert np.isnan(low)
    assert np.isnan(high)
    assert np.isfinite(block_bootstrap(np.tile(values, 41), block, 500, 0)[1:]).all()


def test_tied_forecasts_stay_in_one_calibration_group():
    """Splitting equal forecasts by row order can invent a calibration error."""
    y = np.r_[np.zeros(300), np.ones(200), np.zeros(200), np.ones(300)]
    error, table = reliability(np.full(1000, 0.5), y)
    assert error == pytest.approx(0.0)
    assert [row["count"] for row in table] == [1000]
