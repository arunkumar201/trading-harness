from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from harness_prediction.adapters import market_data_from_panel
from harness_prediction.data import DataQualityError, MarketData, SurvivorshipError
from harness_prediction.sample import sample_market
from harness_prediction.types import DataKind


@pytest.fixture(scope="module")
def market() -> MarketData:
    return sample_market(stocks=20, sessions=150)


def test_fingerprint_ignores_row_order_and_sees_every_value(market):
    shuffled = replace(market, bars=market.bars.sample(frac=1, random_state=3))
    assert shuffled.fingerprint() == market.fingerprint()
    changed = market.bars.copy()
    changed.loc[100, "volume"] += 1
    assert replace(market, bars=changed).fingerprint() != market.fingerprint()


@pytest.mark.parametrize(
    ("column", "value"),
    [("close", 0.0), ("open", np.nan), ("volume", -1.0), ("high", 0.01), ("low", 1e9)],
)
def test_bad_bars_are_refused(market, column, value):
    bars = market.bars.copy()
    bars.loc[5, column] = value
    with pytest.raises(DataQualityError):
        replace(market, bars=bars)


def test_duplicate_rows_and_bad_ids_are_refused(market):
    with pytest.raises(DataQualityError, match="two rows"):
        replace(market, bars=pd.concat([market.bars, market.bars.head(1)]))
    with pytest.raises(DataQualityError, match="NSE:RELIANCE"):
        replace(market, bars=market.bars.assign(instrument_id="RELIANCE"))


def test_a_stock_may_not_vanish_without_a_delisting_record(market):
    assert len(market.delistings) > 0
    with pytest.raises(SurvivorshipError, match="without a delisting record"):
        replace(market, delistings=market.delistings.head(0))


def test_truncated_removes_every_later_fact(market):
    gone = market.delistings.iloc[0]
    before = market.truncated((gone["last_session"] - pd.Timedelta(days=3)).date())
    assert before.sessions.max() < gone["last_session"]
    assert gone["instrument_id"] not in set(before.delistings["instrument_id"])
    member = before.members.set_index("instrument_id").loc[gone["instrument_id"]]
    assert pd.isna(member["end"])


def test_truncating_inside_a_long_suspension_works():
    market = sample_market(stocks=20, sessions=300, seed=4)
    for day in market.sessions[60::7]:
        market.truncated(day.date())


def test_biased_universes_are_reported():
    data = sample_market(stocks=60, sessions=520)
    assert data.survivorship_warning() is None
    alive = set(data.members.loc[data.members["end"].isna(), "instrument_id"])
    winners = MarketData(
        bars=data.bars[data.bars["instrument_id"].isin(alive)],
        members=data.members[data.members["instrument_id"].isin(alive)],
        kind=DataKind.REAL,
        source="test",
        point_in_time_universe=True,
    )
    assert "looks biased" in winners.survivorship_warning()
    assert replace(data, point_in_time_universe=False).survivorship_warning()


def test_panel_adapter_round_trip(market):
    nse = market.bars[market.bars["instrument_id"].str.startswith("NSE:")]
    panel = {
        f: nse.assign(symbol=nse["instrument_id"].str[4:]).pivot(
            index="session", columns="symbol", values=f
        )
        for f in ("open", "high", "low", "close", "volume")
    }
    args = {"source": "x", "synthetic": True, "delistings": market.delistings}
    data = market_data_from_panel(panel, adjusted=True, **args)
    pd.testing.assert_frame_equal(data.bars, nse.reset_index(drop=True))
    assert data.kind is DataKind.SAMPLE
    assert data.survivorship_warning()
    with pytest.raises(ValueError, match="adjusted"):
        market_data_from_panel(panel, adjusted=False, **args)


def test_membership_is_point_in_time():
    market = sample_market(stocks=4, sessions=80)
    days = market.sessions
    members = pd.DataFrame(
        {
            "instrument_id": ["NSE:SAMPLE001", "NSE:SAMPLE001"],
            "start": [days[5], days[40]],
            "end": [days[10], pd.NaT],
        }
    )
    data = replace(market, members=members)
    inside = data.bars[data.membership(data.bars)]
    assert set(inside["instrument_id"]) == {"NSE:SAMPLE001"}
    assert list(inside["session"]) == [*days[5:11], *days[40:]]
    assert data.truncated(days[7].date()).members["end"].isna().all()


def test_a_member_without_any_prices_is_refused(market):
    days = market.sessions
    dead = {"instrument_id": "NSE:DEAD", "start": days[0], "end": days[100]}
    with pytest.raises(SurvivorshipError, match="no price rows"):
        replace(market, members=pd.concat([market.members, pd.DataFrame([dead])]))
    # Joining after the newest session, or leaving before the first one, needs no prices yet.
    later = {"instrument_id": "NSE:LATER", "start": days[-1] + pd.Timedelta(days=1), "end": pd.NaT}
    early = {"instrument_id": "NSE:EARLY", "start": "2000-01-03", "end": "2001-01-01"}
    replace(market, members=pd.concat([market.members, pd.DataFrame([later, early])]))


def test_a_universe_that_hardly_ever_loses_a_member_is_reported():
    days = pd.bdate_range("2021-01-01", periods=520)
    names = [f"NSE:A{i:02d}" for i in range(50)]
    bars = pd.concat(
        pd.DataFrame(
            {"instrument_id": n, "session": days, "open": 1.0, "high": 1.0, "low": 1.0}
        ).assign(close=1.0, volume=1.0)
        for n in names
    )
    members = pd.DataFrame({"instrument_id": names, "start": days[0], "end": pd.NaT})
    members.loc[0, "end"] = days[-1]
    data = MarketData(
        bars=bars,
        members=members,
        kind=DataKind.SAMPLE,
        source="test",
        point_in_time_universe=True,
    )
    assert "looks biased" in data.survivorship_warning()
