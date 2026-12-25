import numpy as np
import pandas as pd
import pytest

from harness_prediction.features import assert_no_lookahead
from harness_prediction.universe import WINDOW, most_traded


def panel(sessions=600, stocks=60, gone=6):
    rng = np.random.default_rng(3)
    days = pd.bdate_range("2021-01-04", periods=sessions)
    names = [f"S{i:03d}" for i in range(stocks)]
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0, 0.01, (sessions, stocks)), axis=0), days, names
    )
    # The later the name, the more it trades.
    volume = pd.DataFrame(
        rng.uniform(900, 1100, close.shape) * 1.3 ** np.arange(stocks), days, names
    ).round()
    out = {"open": close, "high": close * 1.01, "low": close * 0.99, "close": close}
    out["volume"] = volume
    for number in range(gone):  # the busiest leave one after another
        for name in out:
            out[name] = out[name].copy()
            out[name].iloc[300 + 20 * number :, stocks - 1 - number] = np.nan
    return out


def universe(given, most=10, **changes):
    words = {"source": "test", "synthetic": True, "adjusted": True}
    return most_traded(given, most, **words | changes)


def test_the_universe_is_chosen_from_earlier_sessions_only():
    given = panel()
    data = universe(given)
    day = given["close"].index[290]
    assert list(data.members_on(day)) == [f"NSE:S{i:03d}" for i in range(50, 60)]
    changed = {name: frame.copy() for name, frame in given.items()}
    changed["volume"].iloc[291:, 0] *= 1e6  # a later rush into a quiet stock
    assert list(universe(changed).members_on(day)) == list(data.members_on(day))
    assert "NSE:S000" in universe(changed).members_on(given["close"].index[-1])
    assert_no_lookahead(data, checkpoints=3)


def test_stocks_that_left_stay_in_the_past_and_count_as_gone():
    data = universe(panel())
    assert "NSE:S059" in set(data.bars["instrument_id"])
    assert set(data.delistings["instrument_id"]) == {f"NSE:S{i:03d}" for i in range(54, 60)}
    assert data.survivorship_warning() is None


def test_prices_of_todays_stocks_only_are_not_trusted():
    data = universe(panel(gone=0))
    assert data.survivorship_warning() is not None
    assert universe(panel(sessions=300, gone=1)).survivorship_warning() is not None


def test_too_little_history_is_refused():
    with pytest.raises(ValueError, match="not enough history"):
        universe(panel(sessions=WINDOW, gone=0))
