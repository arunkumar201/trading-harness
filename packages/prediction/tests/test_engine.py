"""End to end on SAMPLE data. These tests check the machinery, never whether a model is good."""

import copy
import itertools
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from harness_prediction import engine
from harness_prediction.engine import (
    ReproductionError,
    answer,
    forecast,
    release_checks,
    reproduce,
    train,
)
from harness_prediction.evaluate import (
    BASELINES,
    TrainSettings,
    build_report,
    out_of_sample,
    past_range,
    simulate_picks,
)
from harness_prediction.features import build_features, feature_names
from harness_prediction.labels import build_labels
from harness_prediction.models import LightGbmSettings
from harness_prediction.registry import FileModelRegistry, ModelNotFoundError
from harness_prediction.sample import sample_market
from harness_prediction.store import SqliteForecastStore
from harness_prediction.tools import PredictionTools
from harness_prediction.types import DataKind, ForecastSpec, ModelStatus, RankingPolicy

SPEC = ForecastSpec(horizon=5, target=0.03, loss=0.03)
FAST = TrainSettings(
    min_train_sessions=150,
    test_sessions=60,
    calibration_blocks=2,
    lightgbm=LightGbmSettings(trees=40, min_data_in_leaf=100, learning_rate=0.08),
    bootstrap_rounds=200,
)


@pytest.fixture(scope="module")
def found(tmp_path_factory):
    """A market with a strong planted pattern."""
    data = sample_market(stocks=40, sessions=420, signal=0.3)
    registry = FileModelRegistry(tmp_path_factory.mktemp("found"))
    return data, registry, train(data, SPEC, FAST, registry, threads=2)


@pytest.fixture(scope="module")
def noise(tmp_path_factory):
    """A market with nothing to find."""
    data = sample_market(stocks=40, sessions=420, signal=0.0)
    registry = FileModelRegistry(tmp_path_factory.mktemp("noise"))
    return data, registry, train(data, SPEC, FAST, registry, threads=2)


def check(card, name):
    return next(c for c in card.checks if c.name == name)


def test_a_planted_pattern_is_found(found):
    _, _, card = found
    assert card.report["rank_correlation"]["low"] > 0.05
    assert check(card, "prob_positive_beats_base_rate").passed
    assert check(card, "no_lookahead").passed
    assert check(card, "no_survivorship_bias").passed


def test_nothing_is_found_in_noise(noise):
    _, _, card = noise
    assert abs(card.report["rank_correlation"]["mean"]) < 0.04
    assert not check(card, "ranks_stocks").passed
    assert not check(card, "profitable_after_costs").passed


def test_every_test_period_is_reported(found):
    data, _, card = found
    periods = card.report["periods"]
    assert [p["period"] for p in periods] == list(range(card.report["folds"]))
    sessions = [day.date().isoformat() for day in data.sessions]
    for p in periods:
        assert p["train_start"] <= p["train_end"] <= p["train_label_end"]
        # The embargo: at least the horizon between the last training label and the test.
        gap = sessions.index(p["test_start"]) - sessions.index(p["train_label_end"])
        assert gap > SPEC.horizon
        assert p["test_start"] <= p["test_end"]
        assert p["rank_correlation"] is not None
        assert p["net_per_period"] is not None
    assert sum(p["test_forecasts"] for p in periods) == card.report["test_forecasts"]


def _rank_correlation(data, change=lambda frame, labels, names: (frame, labels)):
    """Walk-forward score after tampering with the features or the labels."""
    frame = build_features(data)
    names = feature_names(frame)
    labels = build_labels(data, frame[["instrument_id", "session"]], SPEC)
    frame, labels = change(frame, labels, names)
    calendar = data.sessions.to_numpy()
    tested = out_of_sample(frame, labels, names, calendar, SPEC.horizon, FAST, 2)
    return build_report(tested, SPEC, FAST)["rank_correlation"]["mean"]


def test_shuffled_labels_give_no_skill(found):
    def shuffle(frame, labels, names):
        order = np.random.default_rng(0).permutation(len(labels))
        mixed = labels.iloc[order].set_axis(labels.index)
        return frame, mixed.assign(label_end=labels["label_end"])

    assert abs(_rank_correlation(found[0], shuffle)) < 0.04


def test_features_are_not_dated_a_session_too_early(found):
    """The planted pattern is slow, so honest features lose almost nothing a session late.

    Features that already hold the next session lose a lot, because the delay takes it away.
    """

    def score(sessions_late):
        def moved(frame, labels, names):
            columns = frame.groupby("instrument_id")[list(names)].shift(sessions_late)
            return frame.assign(**{name: columns[name] for name in names}), labels

        return _rank_correlation(found[0], moved)

    leaking, dated, late = score(-1), score(0), score(1)
    assert dated - late < 0.03
    assert leaking - dated > 0.03  # the same comparison does see a planted leak


def test_sample_data_can_never_be_approved(found):
    _, _, card = found
    assert card.status is ModelStatus.EXPERIMENTAL
    assert not check(card, "real_data").passed
    raw = card.model_dump() | {"status": "approved"}
    with pytest.raises(ValidationError, match="sample data"):
        type(card).model_validate(raw)


def test_a_model_can_be_repeated_exactly(noise):
    data, registry, card = noise
    assert reproduce(data, card.model_id, registry, threads=1) == card
    bars = data.bars.copy()
    bars.loc[0, "volume"] += 1
    with pytest.raises(ReproductionError, match="not the data"):
        reproduce(replace(data, bars=bars), card.model_id, registry)


def test_forecast_uses_nothing_after_its_session(found):
    data, registry, card = found
    day = data.sessions[300].date()
    full = forecast(data, card.model_id, registry, as_of=day)
    cut = forecast(data.truncated(day), card.model_id, registry)
    drop = {"created_at"}
    assert [f.model_dump(exclude=drop) for f in full] == [f.model_dump(exclude=drop) for f in cut]
    assert full
    assert all(f.is_backfill for f in full)


def test_live_and_late_forecasts_are_told_apart(found):
    data, registry, card = found
    day = data.sessions[-1].date()
    close = datetime(day.year, day.month, day.day, 10, 5, tzinfo=UTC)
    live = forecast(data, card.model_id, registry, now=lambda: close)
    assert not any(f.is_backfill for f in live)
    late = forecast(data, card.model_id, registry, now=lambda: close + timedelta(days=4))
    assert all(f.is_backfill for f in late)
    holiday = day + timedelta(days=10)
    waited = forecast(
        data,
        card.model_id,
        registry,
        next_session=holiday,
        now=lambda: close + timedelta(days=4),
    )
    assert not any(f.is_backfill for f in waited)
    with pytest.raises(ValueError, match="not closed"):
        forecast(data, card.model_id, registry, now=lambda: close - timedelta(hours=2))


def test_saved_forecasts_reach_the_tools(found, tmp_path):
    data, registry, card = found
    with SqliteForecastStore(tmp_path / "f.sqlite") as store:
        rows = forecast(data, card.model_id, registry)
        assert store.save(rows) == len(rows)
        assert store.save(forecast(data, card.model_id, registry)) == 0
        tools = PredictionTools(store, registry)
        hidden = tools.call("get_stock_rankings", {"horizon": 5, "data_kind": "sample"})
        assert hidden.data["bullish"] == []
        shown = tools.call(
            "get_stock_rankings",
            {"horizon": 5, "data_kind": "sample", "allow_experimental": True},
        )
        assert shown.data["considered"] == len(rows)
        assert "SAMPLE DATA" in shown.warning
        assert not tools.call("get_stock_rankings", {"horizon": 5}).ok


def _tested(ret, **changes):
    n = len(ret)
    frame = pd.DataFrame(
        {
            "instrument_id": [f"NSE:S{i}" for i in range(n)],
            "session": pd.Timestamp("2024-01-01"),
            "regime": "up_calm",
            "median_turnover": 1e9,
            "daily_volatility": 0.02,
            "entry_filled": True,
            "ret": ret,
            "cost": 0.004,
            "unusual": False,
            "fold": 0,
            "train_start": pd.Timestamp("2023-01-02"),
            "train_end": pd.Timestamp("2023-12-01"),
            "train_label_end": pd.Timestamp("2023-12-15"),
            "lightgbm.expected_return": 0.05,
            "lightgbm.prob_positive": 0.7,
            "lightgbm.prob_loss": 0.1,
        }
    )
    return frame.assign(**changes)


def test_portfolio_pays_costs_and_leaves_unfilled_orders_in_cash():
    policy = RankingPolicy(max_names=4)
    rows = _tested([0.10, 0.02, np.nan], entry_filled=[True, True, False])
    day = simulate_picks(rows, SPEC, policy).iloc[0]
    assert day["gross"] == pytest.approx(0.12 / 4)
    assert day["net"] == pytest.approx((0.12 - 0.008) / 4)
    assert (day["picks"], day["unfilled"]) == (3, 1)
    assert day["excess"] == pytest.approx(0.06 - 0.004 - 0.06)


def test_report_needs_at_least_one_known_result():
    with pytest.raises(ValueError, match="known result"):
        build_report(_tested([np.nan]), SPEC, FAST)


def test_model_refuses_data_of_the_other_kind(found):
    data, registry, card = found
    with pytest.raises(ValueError, match="trained on"):
        forecast(replace(data, kind=DataKind.REAL, calendar=data.sessions), card.model_id, registry)


def test_a_long_horizon_needs_more_test_sessions(found):
    data, _, card = found
    report = card.report | {"test_sessions": 300}

    def enough(horizon):
        checks = release_checks(data, report, None, horizon=horizon)
        return next(c for c in checks if c.name == "enough_test_data").passed

    assert enough(5)
    assert not enough(20)


def test_a_changed_report_is_a_new_model_and_cannot_be_reproduced(noise, monkeypatch):
    """Cost or test code can change the report while the model files stay the same."""
    data, registry, card = noise
    real = engine.build_report
    monkeypatch.setattr(engine, "build_report", lambda *a: real(*a) | {"folds": 99})
    before = {c.model_id for c in registry.list()}
    with pytest.raises(ReproductionError, match="different"):
        reproduce(data, card.model_id, registry, threads=2)
    assert {c.model_id for c in registry.list()} == before  # reproducing never saves
    assert train(data, SPEC, FAST, registry, threads=2).model_id != card.model_id


def test_changed_package_code_is_a_new_model(noise, monkeypatch):
    data, registry, card = noise
    assert card.code_version == engine.source_fingerprint()
    monkeypatch.setattr(engine, "source_fingerprint", lambda: "0" * 64)
    with pytest.raises(ReproductionError, match="code has changed"):
        reproduce(data, card.model_id, registry)
    assert train(data, SPEC, FAST, registry, threads=2).model_id != card.model_id


def test_two_workers_training_the_same_model_both_succeed(noise, tmp_path):
    data, _, _ = noise

    class Racing(FileModelRegistry):
        """The other worker saves between our look-up and our save."""

        lookups = 0

        def card(self, model_id):
            self.lookups += 1
            if self.lookups == 1:
                raise ModelNotFoundError(model_id)
            return super().card(model_id)

    first = train(data, SPEC, FAST, FileModelRegistry(tmp_path), threads=2)
    assert train(data, SPEC, FAST, Racing(tmp_path), threads=2) == first


def _walk_forward_rows(sessions=240, stocks=12):
    """Hand-made test predictions: the model picks the winners, the linear baseline the losers."""
    rng = np.random.default_rng(0)
    days = pd.bdate_range("2023-01-02", periods=sessions)
    wins = np.tile(np.arange(stocks) < 3, sessions)
    ret = np.where(wins, 0.03, -0.01) + rng.normal(0, 0.002, sessions * stocks)
    frame = pd.DataFrame(
        {
            "instrument_id": np.tile([f"NSE:S{i:02d}" for i in range(stocks)], sessions),
            "session": days.repeat(stocks),
            "regime": "up_calm",
            "median_turnover": 1e9,
            "daily_volatility": 0.02,
            "entry_filled": True,
            "ret": ret,
            "positive": (ret > 0) * 1.0,
            "target_hit": 0.0,
            "loss_hit": 0.0,
            "label_end": days.repeat(stocks),
            "cost": 0.004,
            "unusual": False,
            "fold": 0,
            "train_start": days[0],
            "train_end": days[0],
            "train_label_end": days[0],
        }
    )
    nothing = wins & False
    others = {name: nothing for name in BASELINES} | {"linear": ~wins}
    for model, chosen in ({"lightgbm": wins} | others).items():
        frame[f"{model}.expected_return"] = np.where(chosen, 0.03, 0.0)
        frame[f"{model}.prob_positive"] = np.where(chosen, 0.7, 0.5)
        frame[f"{model}.prob_target"] = 0.3
        frame[f"{model}.prob_loss"] = 0.3
        frame[f"{model}.signal"] = rng.normal(size=len(frame))
    return frame


def test_release_checks_compare_against_the_baselines_after_costs():
    report = build_report(_walk_forward_rows(), SPEC, FAST)
    over = report["portfolio"]["net_over_baseline"]
    assert over["linear"]["low"] > 0
    assert over["base_rate"]["low"] > 0
    data = sample_market(stocks=10, sessions=100)

    def passed(changed):
        return {c.name: c.passed for c in release_checks(data, changed, None, horizon=5)}

    assert passed(report)["beats_linear_after_costs"]
    worse = copy.deepcopy(report)
    worse["portfolio"]["net_over_baseline"]["linear"]["low"] = -0.001
    assert not passed(worse)["beats_linear_after_costs"]
    # A better average alone is not enough for the expected return.
    worse["heads"]["expected_return"]["improvement"]["linear"] = {
        "mean": 0.01,
        "low": -0.01,
        "high": 0.02,
    }
    assert not passed(worse)["expected_return_beats_linear"]


def test_a_forecast_is_backfill_when_the_data_has_later_sessions(noise, tmp_path):
    """A Saturday session makes a Friday forecast late, although the next weekday is Monday."""
    data, _, _ = noise
    day = data.sessions[-2].date()
    registry = FileModelRegistry(tmp_path)
    card = train(data.truncated(day), SPEC, FAST, registry, threads=2)
    close = datetime(day.year, day.month, day.day, 10, 5, tzinfo=UTC)
    before = forecast(data.truncated(day), card.model_id, registry, now=lambda: close)
    assert not any(f.is_backfill for f in before)
    after = forecast(data, card.model_id, registry, as_of=day, now=lambda: close)
    assert all(f.is_backfill for f in after)


@pytest.mark.parametrize("which", ["found", "noise"])
def test_every_model_report_holds_the_calibration_table(which, request):
    _, _, card = request.getfixturevalue(which)
    for head in ("prob_positive", "prob_target", "prob_loss"):
        scores = card.report["heads"][head]
        table = scores["reliability"]
        count = sum(row["count"] for row in table)
        assert count == card.report["test_forecasts"]
        gap = sum(row["count"] * abs(row["forecast"] - row["actual"]) for row in table) / count
        assert scores["calibration_error"] == pytest.approx(gap)
        hits = sum(row["count"] * row["actual"] for row in table) / count
        assert scores["actual_rate"] == pytest.approx(hits)
        for row in table:
            assert row["from"] <= row["forecast"] <= row["to"]
            assert row["low"] <= row["actual"] <= row["high"]
        for before, after in itertools.pairwise(table):
            assert before["to"] < after["from"]


def test_a_forecast_says_its_range_and_what_weighed_most(found):
    data, registry, card = found
    rows = forecast(data, card.model_id, registry)
    table = card.report["heads"]["prob_positive"]["reliability"]
    for row in rows:
        low, high = row.prob_positive_range
        assert 0 <= low <= row.prob_positive <= high <= 1
        assert low <= past_range(table, row.prob_positive)[0]
        assert 1 <= len(row.top_features) <= 3
        assert {f.name for f in row.top_features} <= set(card.feature_names)
        sizes = [abs(f.weight) for f in row.top_features]
        assert sizes == sorted(sizes, reverse=True)
    # The planted pattern is momentum, so the stocks with the best chance get it from there.
    best = max(rows, key=lambda row: row.prob_positive)
    assert best.top_features[0].weight > 0


def _unusual_day(data, name="NSE:SAMPLE001"):
    """A move and a volume that the training data never had, on the last session."""
    bars = data.bars.copy()
    row = (bars["instrument_id"] == name) & (bars["session"] == data.sessions[-1])
    for column in ("high", "close"):
        bars.loc[row, column] = bars.loc[row, "open"] * 1.6
    bars.loc[row, "volume"] *= 500
    return replace(data, bars=bars)


def test_an_unusual_input_gets_no_forecast_and_the_reason(found):
    data, registry, card = found
    before = {f.instrument_id: f for f in forecast(data, card.model_id, registry)}
    got = answer(_unusual_day(data), card.model_id, registry)
    refused = {r.instrument_id: r for r in got.refused}
    assert "NSE:SAMPLE001" in before
    assert refused["NSE:SAMPLE001"].reason.startswith("unusual input")
    assert "candle_body" in refused["NSE:SAMPLE001"].reason
    assert {f.instrument_id for f in got.forecasts} == set(before) - {"NSE:SAMPLE001"}


def test_every_member_gets_a_forecast_or_a_reason(found):
    data, registry, card = found
    late = data.members.set_index("instrument_id").loc["NSE:SAMPLE003", "start"]
    paused = "NSE:SAMPLE001"
    day = late + pd.Timedelta(20, "D")
    bars = data.bars
    data = replace(
        data,
        bars=bars[(bars["instrument_id"] != paused) | (bars["session"] < day)],
        suspended=frozenset({paused}),
    ).truncated(day.date())
    got = answer(data, card.model_id, registry)
    reasons = {r.instrument_id: r.reason for r in got.refused}
    names = [f.instrument_id for f in got.forecasts] + list(reasons)
    assert sorted(names) == list(data.members_on(data.sessions[-1]))
    assert reasons[paused] == f"no trade on {data.sessions[-1].date()}"
    assert reasons["NSE:SAMPLE003"].startswith("not enough history: ")
    assert reasons["NSE:SAMPLE003"].endswith(" of 61 sessions")


def test_the_back_test_skips_unusual_inputs_too():
    rows = _tested([0.10, 0.02, 0.03]).assign(unusual=[True, False, False])
    day = simulate_picks(rows, SPEC, RankingPolicy(max_names=4)).iloc[0]
    assert day["picks"] == 2
    assert day["gross"] == pytest.approx(0.05 / 4)


def test_the_bearish_list_is_tested_too():
    rows = _walk_forward_rows()
    losers = rows["instrument_id"].isin(["NSE:S10", "NSE:S11"])
    rows.loc[losers, "ret"] -= 0.03
    rows.loc[losers, "lightgbm.expected_return"] = -0.05
    rows.loc[losers, "lightgbm.prob_positive"] = 0.3
    report = build_report(rows, SPEC, FAST)
    assert report["portfolio"]["bearish_lag_universe"]["low"] > 0


def test_the_calendar_says_when_the_next_session_opens(noise):
    data, registry, card = noise
    day = data.sessions[-1].date()
    reopens = day + timedelta(days=7)
    calendar = [*data.sessions.date, reopens]
    close = datetime(day.year, day.month, day.day, 10, 5, tzinfo=UTC)
    rows = forecast(
        replace(data, calendar=calendar),
        card.model_id,
        registry,
        now=lambda: close + timedelta(days=4),
    )
    assert rows
    assert not any(f.is_backfill for f in rows)
