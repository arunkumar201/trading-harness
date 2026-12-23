"""The simple rules a model must beat, and the rule that decides if it did."""

import numpy as np
import pandas as pd
import pytest

from harness_prediction import evaluate
from harness_prediction.baselines import RULES, RuleHead
from harness_prediction.evaluate import (
    BASELINES,
    EQUAL_WEIGHT,
    MODEL,
    TrainSettings,
    build_report,
    out_of_sample,
    promotion_checks,
)
from harness_prediction.features import build_features, feature_names
from harness_prediction.labels import build_labels
from harness_prediction.models import LinearHead, fit_model
from harness_prediction.sample import sample_market
from harness_prediction.types import ForecastSpec, Head, RankingPolicy

SPEC = ForecastSpec(horizon=5, target=0.03, loss=0.03)
FAST = TrainSettings(bootstrap_rounds=200)
HEADS = [head.value for head in Head]


def _tested(sessions=300, stocks=30, seed=0):
    """A model that knows every true chance, against baselines that know nothing."""
    rng = np.random.default_rng(seed)
    n = sessions * stocks
    days = pd.bdate_range("2023-01-02", periods=sessions)
    chance = 1 / (1 + np.exp(-rng.normal(size=n)))
    up = rng.random(n) < chance
    frame = pd.DataFrame(
        {
            "instrument_id": np.tile([f"NSE:S{i:02d}" for i in range(stocks)], sessions),
            "session": days.repeat(stocks),
            "regime": "up_calm",
            "median_turnover": 1e9,
            "daily_volatility": 0.02,
            "entry_filled": True,
            "ret": np.where(up, 0.03, -0.03),
            "positive": up * 1.0,
            "target_hit": (rng.random(n) < 0.6 * chance) * 1.0,
            "loss_hit": (rng.random(n) < 0.6 * (1 - chance)) * 1.0,
            "cost": 0.004,
            "unusual": False,
            "fold": np.arange(sessions).repeat(stocks) // 60,
            "train_start": days[0],
            "train_end": days[0],
            "train_label_end": days[0],
        }
    )
    _forecast(frame, MODEL, chance)
    for name in BASELINES:
        _forecast(frame, name, np.full(n, 0.5))
        frame[f"{name}.signal"] = rng.normal(size=n)
    return frame


def _forecast(frame, name, chance):
    frame[f"{name}.expected_return"] = 0.06 * chance - 0.03
    frame[f"{name}.prob_positive"] = chance
    frame[f"{name}.prob_target"] = 0.6 * chance
    frame[f"{name}.prob_loss"] = 0.6 * (1 - chance)


def _failed(tested):
    return {c.name for c in promotion_checks(build_report(tested, SPEC, FAST)) if not c.passed}


@pytest.fixture(scope="module")
def tested():
    return _tested()


def test_a_model_that_knows_more_is_promoted(tested):
    assert _failed(tested) == set()


@pytest.mark.parametrize("baseline", BASELINES)
def test_a_model_equal_to_a_baseline_is_not_promoted(tested, baseline):
    """Both know everything, so the model adds nothing to that baseline."""
    same = tested.copy()
    for head in HEADS:
        same[f"{baseline}.{head}"] = same[f"{MODEL}.{head}"]
    same[f"{baseline}.signal"] = same[f"{MODEL}.expected_return"]
    failed = _failed(same)
    assert {f"{head}_beats_{baseline}" for head in HEADS} <= failed
    assert all(baseline in name for name in failed)


def test_a_model_that_earns_no_more_than_equal_weight_is_not_promoted(tested):
    """Equal weight makes no forecast, so only the money can say that the model adds nothing."""
    report = build_report(tested, SPEC, FAST)
    report["portfolio"]["net_over_baseline"][EQUAL_WEIGHT] = dict.fromkeys(("mean", "low"), 0.0)
    for period in report["periods"]:
        period["compared"][EQUAL_WEIGHT] = period["compared"][MODEL]
    assert {c.name for c in promotion_checks(report) if not c.passed} == {
        "beats_equal_weight_after_costs",
        "beats_equal_weight_in_most_periods",
    }


def test_a_model_that_is_the_linear_baseline_fails_the_whole_way_through(monkeypatch):
    real = evaluate.head_factories
    monkeypatch.setattr(
        evaluate, "head_factories", lambda s, threads: real(s, threads) | {MODEL: LinearHead}
    )
    data = sample_market(stocks=30, sessions=420, signal=0.3)
    frame = build_features(data)
    names = feature_names(frame)
    settings = TrainSettings(min_train_sessions=150, calibration_blocks=2, bootstrap_rounds=200)
    labels = build_labels(data, frame[["instrument_id", "session"]], SPEC)
    rows = out_of_sample(frame, labels, names, data.sessions.to_numpy(), 5, settings, 1)
    report = build_report(rows, SPEC, settings)
    assert report["portfolio"]["net_over_baseline"]["linear"]["mean"] == 0
    failed = {c.name for c in promotion_checks(report) if not c.passed}
    assert {f"{head}_beats_linear" for head in HEADS} <= failed
    assert {"beats_linear_after_costs", "beats_linear_in_most_periods"} <= failed


@pytest.mark.parametrize("seed", range(5))
def test_a_random_model_is_not_promoted(tested, seed):
    guess = tested.copy()
    _forecast(guess, MODEL, np.random.default_rng(seed).uniform(0.2, 0.8, len(guess)))
    failed = _failed(guess)
    assert {f"{head}_beats_base_rate" for head in HEADS} <= failed
    assert "beats_base_rate_after_costs" in failed
    assert "prob_positive_calibrated" in failed


def test_one_lucky_period_is_not_enough(tested):
    """The average over all sessions is far ahead, but four of five periods lost money."""
    lucky = tested.copy()
    first = lucky["fold"] == 0
    up = lucky["positive"] > 0
    lucky.loc[first & up, "ret"] = 0.5
    lucky.loc[~first, "ret"] = np.where(up[~first], 0.001, -0.03)
    report = build_report(lucky, SPEC, FAST)
    assert report["portfolio"]["net_over_baseline"]["base_rate"]["mean"] > 0.01
    checks = {c.name: c for c in promotion_checks(report)}
    assert not checks["beats_base_rate_in_most_periods"].passed
    assert "1 of 5 test periods" in checks["beats_base_rate_in_most_periods"].detail


def test_an_uncalibrated_model_is_not_promoted(tested):
    sure = tested.copy()
    sure[f"{MODEL}.prob_positive"] = (sure[f"{MODEL}.prob_positive"] > 0.5) * 0.98 + 0.01
    assert "prob_positive_calibrated" in _failed(sure)


def test_scores_match_a_hand_calculation():
    """Two sessions of three stocks. One name may be bought per session, with all the money."""
    day = pd.Timestamp("2024-01-01")
    rows = pd.DataFrame(
        {
            "instrument_id": ["NSE:A", "NSE:B", "NSE:C"] * 2,
            "session": [day] * 3 + [day + pd.Timedelta(1, "D")] * 3,
            "regime": "up_calm",
            "median_turnover": [1e9, 1e9, 1.0] + [1e9] * 3,
            "daily_volatility": 0.02,
            "entry_filled": [True] * 5 + [False],
            "ret": [0.10, -0.02, 0.30, 0.04, -0.06, np.nan],
            "positive": [1, 0, 1, 1, 0, np.nan],
            "target_hit": [1, 0, 1, 1, 0, np.nan],
            "loss_hit": [0, 0, 0, 0, 1, np.nan],
            "cost": 0.01,
            "unusual": False,
            "fold": [0, 0, 0, 1, 1, 1],
            "train_start": day,
            "train_end": day,
            "train_label_end": day,
        }
    )
    for name in (MODEL, *BASELINES):
        _forecast(rows, name, np.array([0.8, 0.4, 0.5, 0.9, 0.2, 0.5]))
        rows[f"{name}.signal"] = [1.0, 2.0, 3.0, 1.0, 2.0, 3.0]
    settings = FAST.model_copy(update={"policy": RankingPolicy(max_names=1)})
    report = build_report(rows, SPEC, settings)

    first, second = (p["compared"] for p in report["periods"])
    assert first[MODEL]["brier_score"] == pytest.approx((0.04 + 0.16 + 0.25) / 3)
    assert second[MODEL]["brier_score"] == pytest.approx((0.01 + 0.04) / 2)
    assert first[MODEL]["log_loss"] == pytest.approx(-np.log(0.8 * 0.6 * 0.5) / 3)
    # The order was C, A, B and the model said A, C, B.
    assert first[MODEL]["rank_correlation"] == pytest.approx(0.5)
    # The model buys A twice. The rule wants C, which trades too little on the first day, so it
    # takes B, and on the second day its order for C is not filled.
    assert [p[MODEL]["net_per_period"] for p in (first, second)] == pytest.approx([0.09, 0.03])
    assert first["reversal"]["net_per_period"] == pytest.approx(-0.03)
    assert second["reversal"]["net_per_period"] == 0
    # Equal parts of A and B, then of A, B and the unfilled C.
    assert first[EQUAL_WEIGHT]["net_per_period"] == pytest.approx((0.09 - 0.03) / 2)
    assert second[EQUAL_WEIGHT]["net_per_period"] == pytest.approx((0.03 - 0.07) / 3)
    assert first[EQUAL_WEIGHT]["brier_score"] is None

    table = report["comparison"]
    assert list(table) == [MODEL, *BASELINES, EQUAL_WEIGHT]
    assert table[MODEL]["net_per_period"]["mean"] == pytest.approx(0.06)
    assert table[MODEL]["brier_score"] == pytest.approx((0.04 + 0.16 + 0.25 + 0.01 + 0.04) / 5)
    assert table["reversal"]["net_per_period"]["mean"] == pytest.approx(-0.015)


def test_the_rules_read_the_right_direction():
    x = pd.DataFrame(
        {"ret_1": [-0.02, 0.0, 0.02], "ret_5": [0.1, 0.0, -0.1], "momentum_252_21": [-0.5, 0, 0.5]}
    )
    y = np.array([0.0, 1.0, 0.0])
    for make in RULES.values():
        assert (np.diff(make().fit(x, y, Head.EXPECTED_RETURN).predict(x)) > 0).all()
        assert (np.diff(make().fit(x, y, Head.PROB_POSITIVE).predict(x)) > 0).all()
        assert (np.diff(make().fit(x, y, Head.PROB_LOSS).predict(x)) < 0).all()


def test_a_rule_without_its_feature_says_the_average():
    x = pd.DataFrame({"momentum_252_21": [np.nan] * 4})
    y = np.array([0.0, 1.0, 0.0, 0.0])
    rule = RULES["momentum_12_1"]()
    assert rule.fit(x, y, Head.PROB_POSITIVE).predict(x) == pytest.approx(0.25)
    assert np.isnan(rule.signal(x)).all()


def test_a_rule_that_does_not_work_ends_at_the_average():
    """Calibration may flatten a rule but never turn it round, or reversal would be momentum."""
    rng = np.random.default_rng(0)
    at = np.repeat(np.arange(200), 20)
    calendar = pd.bdate_range("2020-01-01", periods=205).to_numpy()
    signal = rng.normal(size=len(at))
    y = (rng.random(len(at)) < 1 / (1 + np.exp(signal))).astype(float)
    labels = pd.DataFrame(
        {"ret": y, "positive": y, "target_hit": y, "loss_hit": 1 - y, "label_end": calendar[at + 1]}
    )
    model = fit_model(
        lambda: RuleHead("ret_1", 1),
        pd.DataFrame({"ret_1": signal}),
        labels,
        calendar[at],
        calendar,
        calibration_blocks=2,
        embargo=1,
        method="sigmoid",
    )
    got = model.predict(pd.DataFrame({"ret_1": [-2.0, 0.0, 2.0]}))
    for head in Head:
        assert np.ptp(got[head]) < 1e-9
