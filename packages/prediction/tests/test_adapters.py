import numpy as np
import pandas as pd
import pytest

from harness_prediction import SurvivorshipError
from harness_prediction.adapters import FIELDS, market_data_from_panel
from harness_prediction.data import DataQualityError

DAYS = pd.bdate_range("2024-01-01", periods=30)


def panel(index=DAYS):
    return {f: pd.DataFrame(100.0, index=index, columns=["A", "B"]) for f in FIELDS}


def build(frames, **kwargs):
    return market_data_from_panel(
        frames, source="x", synthetic=False, adjusted=True, calendar=DAYS, **kwargs
    )


def test_frames_must_have_the_same_sessions_and_symbols():
    frames = panel()
    frames["volume"] = frames["volume"].drop(columns="B")
    with pytest.raises(DataQualityError, match="same sessions and symbols"):
        build(frames)
    frames = panel()
    frames["close"] = frames["close"].iloc[:-1]
    with pytest.raises(DataQualityError, match="same sessions and symbols"):
        build(frames)


def test_a_half_filled_bar_is_an_error_not_a_dropped_day():
    frames = panel()
    frames["volume"].iloc[5:8, 0] = np.nan
    with pytest.raises(DataQualityError, match="3 bars have some values missing"):
        build(frames)


def test_a_bar_with_no_values_at_all_means_the_stock_did_not_trade():
    frames = panel()
    for f in FIELDS:
        frames[f].iloc[5, 0] = np.nan
    assert len(build(frames).bars) == 2 * len(DAYS) - 1


@pytest.mark.parametrize("axis", [0, 1])
def test_a_symbol_or_session_with_no_prices_is_not_silently_dropped(axis):
    frames = panel()
    for f in FIELDS:
        if axis:
            frames[f].iloc[:, 0] = np.nan
        else:
            frames[f].iloc[3] = np.nan
    with pytest.raises(DataQualityError, match="no prices at all"):
        build(frames)


@pytest.mark.parametrize("zone", ["Asia/Kolkata", "UTC"])
def test_timezone_aware_sessions_become_indian_dates(zone):
    index = DAYS.tz_localize("Asia/Kolkata").tz_convert(zone)
    assert list(build(panel(index)).sessions) == list(DAYS)


def test_the_universe_is_point_in_time_only_when_the_caller_says_so():
    members = pd.DataFrame({"instrument_id": ["NSE:A", "NSE:B"], "start": DAYS[0], "end": pd.NaT})
    assert not build(panel(), members=members).point_in_time_universe
    assert build(panel(), members=members, point_in_time_universe=True).point_in_time_universe
    with pytest.raises(ValueError, match="members"):
        build(panel(), point_in_time_universe=True)


def test_a_stock_that_stopped_trading_is_an_error_unless_named():
    days = pd.bdate_range("2026-01-01", periods=30)
    frame = pd.DataFrame(100.0, index=days, columns=["ALPHA", "BETA"])
    frame.loc[days[5] :, "BETA"] = np.nan
    panel = {name: frame for name in FIELDS}
    options = {"source": "test", "synthetic": True, "adjusted": True}
    with pytest.raises(SurvivorshipError):
        market_data_from_panel(panel, **options)
    data = market_data_from_panel(panel, suspended=frozenset({"NSE:BETA"}), **options)
    assert set(data.bars["instrument_id"]) == {"NSE:ALPHA", "NSE:BETA"}
