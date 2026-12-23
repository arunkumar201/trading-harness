from dataclasses import replace
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from harness_prediction.costs import CostSettings
from harness_prediction.dataset import IST, build_dataset
from harness_prediction.features import FEATURES, build_features, feature_names
from harness_prediction.labels import build_labels
from harness_prediction.sample import sample_market
from harness_prediction.types import ForecastSpec


@pytest.fixture(scope="module")
def market():
    return sample_market(stocks=20, sessions=160)


@pytest.fixture(scope="module")
def rows(market):
    return build_dataset(market)


def test_each_row_says_when_it_was_known_and_from_what(market, rows):
    names = list(feature_names(build_features(market)))
    pd.testing.assert_frame_equal(rows[names], build_features(market)[names])
    first = rows.iloc[0]
    day = first["session"]
    assert first["available_at"] == datetime(day.year, day.month, day.day, 15, 35, tzinfo=IST)
    assert str(rows["available_at"].dt.tz) == "UTC"
    assert set(rows["dataset_version"]) == {market.fingerprint()}
    assert rows["feature_version"].nunique() == 1
    few = build_dataset(market, specs=[FEATURES["ret_5"]], horizons=[5])
    assert few["feature_version"].iloc[0] != first["feature_version"]


@pytest.mark.parametrize("horizon", [1, 5, 20])
def test_a_label_is_the_return_after_charges_from_the_next_open(market, rows, horizon):
    row = rows[(rows["instrument_id"] == "NSE:SAMPLE001")].iloc[5]
    bars = market.bars[market.bars["instrument_id"] == "NSE:SAMPLE001"].set_index("session")
    at = market.sessions.get_loc(row["session"])
    entry, end = market.sessions[at + 1], market.sessions[at + horizon]
    before = bars.loc[end, "close"] / bars.loc[entry, "open"] - 1
    free = build_dataset(
        market,
        horizons=[horizon],
        costs=CostSettings(half_spread=0, impact=0, depository_charge=0),
    ).loc[row.name, f"net_return_{horizon}"]
    # NSE charges on both sides: STT, stamp duty, exchange and SEBI fees with GST.
    fees = 2 * 0.001 + 0.00015 + 2 * (0.0000335 + 0.000001) * 1.18
    assert free == pytest.approx(before - fees)
    assert row[f"net_return_{horizon}"] < free
    assert row[f"label_available_at_{horizon}"].tz_convert(IST).date() == end.date()


def test_the_past_shows_every_label_known_then_and_no_other(market, rows):
    day = market.sessions[120]
    then = build_dataset(market.truncated(day.date()))
    now = rows[rows["session"] <= day].reset_index(drop=True)
    close = now.loc[now["session"] == day, "available_at"].iloc[0]
    for horizon in (1, 5, 20):
        known = now[f"label_available_at_{horizon}"] <= close
        assert 0 < known.sum() < len(now)
        assert (then[f"net_return_{horizon}"].notna() == known).all()
        np.testing.assert_allclose(
            then.loc[known, f"net_return_{horizon}"], now.loc[known, f"net_return_{horizon}"]
        )


def test_an_unfilled_order_has_no_label(market, rows):
    row = rows[(rows["instrument_id"] == "NSE:SAMPLE001")].iloc[5]
    entry = market.sessions[market.sessions.get_loc(row["session"]) + 1]
    bars = market.bars
    shut = replace(
        market, bars=bars[(bars["instrument_id"] != "NSE:SAMPLE001") | (bars["session"] != entry)]
    )
    got = build_dataset(shut).loc[row.name]
    assert got["session"] == row["session"]
    assert np.isnan(got["net_return_5"])
    assert pd.isna(got["label_available_at_5"])


def test_the_label_is_the_models_label_minus_costs(market, rows):
    keys = rows[["instrument_id", "session"]]
    before = build_labels(market, keys, ForecastSpec(horizon=5, target=0.03, loss=0.03))["ret"]
    cost = (before - rows["net_return_5"]).dropna()
    assert (cost > 0).all()
    assert cost.median() < 0.02


def test_an_evening_session_is_known_in_the_evening(market):
    def closed_at(day):
        return datetime(day.year, day.month, day.day, 19, 15, tzinfo=IST)

    rows = build_dataset(market, horizons=[1], closed_at=closed_at)
    assert set(rows["available_at"].dt.tz_convert(IST).dt.hour) == {19}
