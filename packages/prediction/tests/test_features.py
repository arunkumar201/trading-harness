from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from harness_prediction.features import (
    LookaheadError,
    assert_no_lookahead,
    build_features,
    feature_names,
)
from harness_prediction.sample import sample_market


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
