from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from harness_prediction.data import MarketData, SurvivorshipError
from harness_prediction.labels import UNKNOWN_DELISTING_LOSS, build_labels
from harness_prediction.types import DataKind, ForecastSpec

SPEC = ForecastSpec(horizon=3, target=0.05, loss=0.05)
DAYS = pd.bdate_range("2024-01-01", periods=30)


def market(rows, delistings=(), other_days=DAYS):
    """``rows``: day number -> (open, high, low, close) for NSE:X. NSE:Y trades every day."""
    bars = [("NSE:X", DAYS[d], *prices, 1000.0) for d, prices in rows.items()]
    bars += [("NSE:Y", d, 50.0, 50.5, 49.5, 50.0, 1000.0) for d in other_days]
    return MarketData(
        bars=pd.DataFrame(
            bars, columns=["instrument_id", "session", "open", "high", "low", "close", "volume"]
        ),
        members=pd.DataFrame(
            {"instrument_id": ["NSE:X", "NSE:Y"], "start": DAYS[0], "end": pd.NaT}
        ),
        delistings=pd.DataFrame(
            delistings, columns=["instrument_id", "last_session", "terminal_price"]
        ),
        kind=DataKind.SAMPLE,
        source="hand-made",
        point_in_time_universe=True,
    )


def label(data, day, spec=SPEC):
    keys = pd.DataFrame({"instrument_id": ["NSE:X"], "session": [DAYS[day]]})
    return build_labels(data, keys, spec).iloc[0]


def flat(days, price=100.0):
    return {d: (price, price + 1, price - 1, price) for d in days}


def test_entry_is_next_open_and_exit_is_close_at_the_horizon():
    rows = flat(range(30))
    rows[5] = (500.0, 900.0, 1.0, 100.0)  # the forecast day itself must not count
    rows[6] = (100.0, 103.0, 99.0, 102.0)
    rows[7] = (102.0, 106.0, 101.0, 104.0)
    rows[8] = (104.0, 104.5, 103.0, 103.0)
    rows[9] = (103.0, 200.0, 1.0, 103.0)  # after the exit, must not count either
    got = label(market(rows), 5)
    assert got["ret"] == pytest.approx(0.03)
    assert (got["positive"], got["target_hit"], got["loss_hit"]) == (1, 1, 0)
    assert got["label_end"] == DAYS[8]


def test_target_and_loss_can_both_be_hit():
    rows = flat(range(30))
    rows[7] = (100.0, 106.0, 94.0, 100.0)
    got = label(market(rows), 5)
    assert (got["target_hit"], got["loss_hit"], got["positive"]) == (1, 1, 0)


def test_unknown_future_is_not_labelled():
    got = label(market(flat(range(30))), 27)
    assert np.isnan(got["ret"])
    assert pd.isna(got["label_end"])


def test_suspended_at_exit_waits_for_the_next_trade():
    rows = flat([*range(7), *range(12, 30)])
    rows[12] = (80.0, 81.0, 79.0, 80.0)
    got = label(market(rows), 5)
    assert got["ret"] == pytest.approx(-0.2)
    assert got["label_end"] == DAYS[12]


def test_locked_lower_circuit_cannot_be_sold():
    rows = flat(range(30))
    rows[8] = (90.0, 90.0, 90.0, 90.0)
    rows[9] = (81.0, 81.0, 81.0, 81.0)
    rows[10] = (75.0, 78.0, 74.0, 76.0)
    got = label(market(rows), 5)
    assert got["ret"] == pytest.approx(-0.24)
    assert got["label_end"] == DAYS[10]


def test_locked_upper_circuit_and_suspension_block_the_purchase():
    rows = flat(range(30))
    rows[6] = (110.0, 110.0, 110.0, 110.0)
    got = label(market(rows), 5)
    assert not got["entry_filled"]
    assert np.isnan(got["ret"])
    missing = flat([d for d in range(30) if d != 6])
    assert not label(market(missing), 5)["entry_filled"]


@pytest.mark.parametrize(
    ("terminal", "expected"), [(20.0, -0.8), (np.nan, -UNKNOWN_DELISTING_LOSS)]
)
def test_delisted_stock_keeps_its_loss(terminal, expected):
    data = market(flat(range(8)), [("NSE:X", DAYS[7], terminal)])
    got = label(data, 5)
    assert got["ret"] == pytest.approx(expected)
    assert (got["positive"], got["loss_hit"]) == (0, 1)
    assert got["label_end"] == DAYS[8]


def _without_volume(data, symbol, days):
    bars = data.bars.copy()
    bars.loc[
        (bars["instrument_id"] == symbol) & bars["session"].isin(DAYS[list(days)]), "volume"
    ] = 0
    return replace(data, bars=bars)


def test_a_bar_without_volume_is_not_a_trade():
    rows = flat(range(30))
    rows[6] = (100.0, 300.0, 1.0, 100.0)
    data = market(rows)
    # No entry on the day with no trade.
    assert not label(_without_volume(data, "NSE:X", [6]), 5)["entry_filled"]
    # A high or low that nobody traded at is not a target or loss hit.
    rows = flat(range(30))
    rows[7] = (100.0, 300.0, 1.0, 100.0)
    got = label(_without_volume(market(rows), "NSE:X", [7]), 5)
    assert (got["target_hit"], got["loss_hit"]) == (0, 0)
    # And the exit waits for the next real trade.
    rows = flat(range(30))
    rows[9] = (80.0, 81.0, 79.0, 80.0)
    got = label(_without_volume(market(rows), "NSE:X", [8]), 5)
    assert got["ret"] == pytest.approx(-0.2)
    assert got["label_end"] == DAYS[9]


def test_bars_without_volume_do_not_hide_a_vanished_stock():
    with pytest.raises(SurvivorshipError):
        _without_volume(market(flat(range(30))), "NSE:X", range(10, 30))


def test_a_delisting_result_is_known_only_after_the_delisting():
    """Suspended on day 10, delisted on day 20: nobody could know the result before day 21."""
    data = market(flat(range(11)), [("NSE:X", DAYS[20], 0.0)])
    got = label(data, 9)
    assert got["ret"] == pytest.approx(-1.0)
    assert got["label_end"] == DAYS[21]
    assert np.isnan(label(data.truncated(DAYS[15].date()), 9)["ret"])
    assert label(data.truncated(DAYS[21].date()), 9)["label_end"] == DAYS[21]


@pytest.mark.parametrize("last_session", [DAYS[29], DAYS[29] + pd.Timedelta(days=30)])
def test_a_delisting_that_is_not_over_yet_has_no_result(last_session):
    got = label(market(flat(range(11)), [("NSE:X", last_session, 0.0)]), 9)
    assert np.isnan(got["ret"])
    assert pd.isna(got["label_end"])
    assert got["entry_filled"]
