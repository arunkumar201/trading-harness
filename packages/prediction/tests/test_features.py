import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from harness_prediction.alpha158 import alpha158
from harness_prediction.features import (
    FEATURES,
    FeatureInputs,
    LookaheadError,
    assert_no_lookahead,
    build_features,
    compute,
    feature_names,
    feature_set_version,
)
from harness_prediction.sample import sample_market

VALUES = Path(__file__).parent / "feature_values.json"
EVERY = FEATURES | alpha158()


@pytest.fixture(scope="module")
def market():
    return sample_market(stocks=20, sessions=220)


@pytest.fixture(scope="module")
def frame(market):
    return build_features(market)


def test_features_do_not_look_ahead(market, frame):
    assert_no_lookahead(market, frame, checkpoints=12)


def _leak_next_return(data):
    out = build_features(data)
    out["leak"] = out.groupby("instrument_id")["close"].pct_change().shift(-1)
    return out


def _leak_whole_sample_mean(data):
    out = build_features(data)
    out["leak"] = out["ret_5"] - out["ret_5"].mean()
    return out


def _leak_future_exit_from_universe(data):
    out = build_features(data)
    out["leak"] = out["instrument_id"].isin(data.delistings["instrument_id"]).astype(float)
    return out


@pytest.mark.parametrize(
    "leaky", [_leak_next_return, _leak_whole_sample_mean, _leak_future_exit_from_universe]
)
def test_the_lookahead_check_catches_planted_leaks_and_names_them(market, leaky):
    with pytest.raises(LookaheadError, match=r"^look-ahead in leak:"):
        assert_no_lookahead(market, build=leaky)


def test_a_leak_that_picks_the_stocks_is_named(market):
    def survivors(data):
        out = build_features(data)
        last = data.bars.groupby("instrument_id")["session"].max()
        return out[out["instrument_id"].map(last) == data.sessions[-1]].reset_index(drop=True)

    with pytest.raises(LookaheadError, match=r"^look-ahead in which stocks are listed:"):
        assert_no_lookahead(market, build=survivors)


def test_changing_the_future_does_not_change_the_past(market, frame):
    cut = market.sessions[150]
    bars = market.bars.copy()
    later = bars["session"] > cut
    bars.loc[later, ["open", "high", "low", "close"]] *= 1.3  # not so much that it looks unadjusted
    bars.loc[later, "volume"] *= 9
    changed = build_features(replace(market, bars=bars))
    pd.testing.assert_frame_equal(
        frame[frame["session"] <= cut], changed[changed["session"] <= cut], rtol=1e-6
    )


def test_adjustment_scale_does_not_leak(market, frame):
    """Back-adjusting for a later split rescales the past. Features must not notice."""
    bars = market.bars.copy()
    one = bars["instrument_id"] == "NSE:SAMPLE001"
    bars.loc[one, ["open", "high", "low", "close"]] /= 10
    bars.loc[one, "volume"] *= 10
    names = list(feature_names(frame))
    scaled = build_features(replace(market, bars=bars))
    pd.testing.assert_frame_equal(frame[names], scaled[names], rtol=1e-3, atol=1e-6)


def test_only_members_with_enough_history(market, frame):
    assert np.isfinite(frame["ret_60"]).all()
    late = market.members.set_index("instrument_id").loc["NSE:SAMPLE003", "start"]
    first = frame.loc[frame["instrument_id"] == "NSE:SAMPLE003", "session"].min()
    assert first > late + pd.Timedelta(days=60)
    assert set(frame["regime"]) <= {
        "unknown",
        "up_calm",
        "up_volatile",
        "down_calm",
        "down_volatile",
    }


@pytest.fixture(scope="module")
def steady():
    """Two stocks that trade every day, so that bars and sessions count the same."""
    return sample_market(stocks=2, sessions=270)


@pytest.fixture(scope="module")
def latest(steady):
    inputs = FeatureInputs(steady)
    return {name: inputs.value(spec) for name, spec in EVERY.items()}


def _last_sessions(data, count):
    return replace(data, bars=data.bars[data.bars["session"] >= data.sessions[-count]])


@pytest.mark.parametrize("name", EVERY)
def test_a_feature_needs_exactly_its_lookback_and_inputs(steady, latest, name):
    """With ``lookback`` bars the value is the same as with all of them. With one less it is not
    available. Columns it does not declare may hold anything."""
    spec = EVERY[name]
    whole = latest[name].groupby(steady.bars["instrument_id"]).last()
    assert whole.notna().all()

    enough = FeatureInputs(_last_sessions(steady, spec.lookback))
    others = [c for c in ("open", "high", "low", "close", "volume") if c not in spec.inputs]
    enough.bars = enough.bars.assign(**dict.fromkeys(others, np.nan))
    got = enough.value(spec).groupby(enough.bars["instrument_id"]).last()
    np.testing.assert_allclose(got, whole, rtol=1e-6, atol=1e-9)

    if spec.lookback > 1:
        short = compute(spec, _last_sessions(steady, spec.lookback - 1))
        assert list(short.index) == ["BSE:SAMPLE000", "NSE:SAMPLE001"]
        assert short.isna().all()


def test_the_copied_features_do_not_look_ahead(market):
    chosen = list(alpha158().values())
    assert len(chosen) == 154
    assert_no_lookahead(market, build=lambda data: build_features(data, chosen), checkpoints=3)


@pytest.mark.parametrize("day", [100, 219])
def test_training_and_live_values_are_equal(market, frame, day):
    session = market.sessions[day]
    live = market.truncated(session.date())
    row = frame[frame["session"] == session].set_index("instrument_id")
    for spec in FEATURES.values():
        values = compute(spec, live)
        assert set(row.index) <= set(values.index)
        np.testing.assert_allclose(
            values[row.index].to_numpy("float64", na_value=np.nan), row[spec.name], rtol=1e-6
        )


def test_a_member_without_the_history_is_not_available_and_never_zero(market):
    late = market.members.set_index("instrument_id").loc["NSE:SAMPLE003", "start"]
    young = market.truncated((late + pd.Timedelta(days=10)).date())
    values = compute(FEATURES["ret_20"], young)
    assert values["NSE:SAMPLE003"] is pd.NA
    assert values.drop("NSE:SAMPLE003").notna().all()
    assert compute(FEATURES["ret_1"], young).notna().all()


def test_a_stock_that_does_not_trade_today_is_not_available(market):
    bars = market.bars
    today = market.sessions[-1]
    paused = replace(
        market, bars=bars[(bars["instrument_id"] != "NSE:SAMPLE001") | (bars["session"] < today)]
    )
    assert compute(FEATURES["ret_5"], paused)["NSE:SAMPLE001"] is pd.NA


def test_a_new_stock_does_not_count_as_weak(steady):
    """It has no 20-session range yet, so the market breadth must leave it out."""
    bars = steady.bars
    late = replace(
        steady,
        bars=bars[
            (bars["instrument_id"] != "NSE:SAMPLE001") | (bars["session"] >= steady.sessions[-5])
        ],
    )
    old = compute(FEATURES["rsv_20"], late)["BSE:SAMPLE000"]
    assert set(compute(FEATURES["market_breadth"], late)) == {float(old > 0.5)}


def test_the_version_names_the_exact_set_of_features():
    specs = list(FEATURES.values())
    assert feature_set_version(specs) == feature_set_version(reversed(specs))
    assert feature_set_version(specs) != feature_set_version(specs[1:])
    changed = [replace(specs[0], version=2), *specs[1:]]
    assert feature_set_version(specs) != feature_set_version(changed)


def test_a_changed_formula_needs_a_new_version(steady):
    """Raise the version of the feature you changed, then update its line in this file."""
    saved = json.loads(VALUES.read_text())
    now = {spec.key: float(compute(spec, steady).iloc[0]) for spec in FEATURES.values()}
    assert now == pytest.approx(saved, rel=1e-6, abs=1e-9)
