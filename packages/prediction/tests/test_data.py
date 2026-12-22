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
        calendar=data.sessions,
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


def _two_stocks(days, **changes):
    """Two flat stocks with a bar on every day of ``days``."""
    bars = pd.concat(
        pd.DataFrame(
            {"instrument_id": n, "session": days, "open": 100.0, "high": 101.0, "low": 99.0}
        ).assign(close=100.0, volume=1000.0)
        for n in ("NSE:X", "NSE:Y")
    ).reset_index(drop=True)
    members = pd.DataFrame({"instrument_id": ["NSE:X", "NSE:Y"], "start": days[0], "end": pd.NaT})
    values = {"bars": bars, "members": members, "kind": DataKind.SAMPLE, "source": "t"}
    return MarketData(**values | {"point_in_time_universe": True} | changes)


WEEKDAYS = pd.bdate_range("2024-01-22", periods=10)
HOLIDAY = pd.Timestamp("2024-01-26")
OPEN_DAYS = WEEKDAYS[WEEKDAYS != HOLIDAY]


def test_a_placeholder_row_on_a_holiday_does_not_make_it_a_session():
    data = _two_stocks(OPEN_DAYS)
    placeholder = data.bars.head(1).assign(session=HOLIDAY, volume=0.0)
    padded = replace(data, bars=pd.concat([data.bars, placeholder]))
    assert list(padded.sessions) == list(OPEN_DAYS)


def test_real_data_needs_the_exchange_calendar():
    with pytest.raises(DataQualityError, match="calendar"):
        _two_stocks(OPEN_DAYS, kind=DataKind.REAL)
    data = _two_stocks(OPEN_DAYS, kind=DataKind.REAL, calendar=OPEN_DAYS)
    assert list(data.sessions) == list(OPEN_DAYS)


def test_bars_and_calendar_must_agree():
    with pytest.raises(DataQualityError, match="not in the calendar"):
        _two_stocks(WEEKDAYS, calendar=OPEN_DAYS)
    with pytest.raises(DataQualityError, match="no bars at all"):
        _two_stocks(OPEN_DAYS, calendar=WEEKDAYS)
    # Days after the newest bar are fine: they are only used to know the next session.
    data = _two_stocks(OPEN_DAYS[:5], calendar=OPEN_DAYS)
    assert data.sessions[-1] == OPEN_DAYS[4]
    assert data.next_session(OPEN_DAYS[3].date()) == OPEN_DAYS[4].date()
    assert data.next_session(OPEN_DAYS[-1].date()) is None


@pytest.mark.parametrize("factor", [0.5, 2.0])
def test_an_overnight_halving_or_doubling_is_treated_as_unadjusted(factor):
    data = _two_stocks(OPEN_DAYS)
    bars = data.bars.copy()
    after = (bars["instrument_id"] == "NSE:X") & (bars["session"] >= OPEN_DAYS[5])
    bars.loc[after, ["open", "high", "low", "close"]] *= factor
    with pytest.raises(DataQualityError, match="unadjusted"):
        replace(data, bars=bars)
    real = frozenset({("NSE:X", OPEN_DAYS[5].date())})
    assert len(replace(data, bars=bars, real_moves=real).bars) == len(bars)


def test_an_end_date_after_the_data_is_not_a_leaver():
    """Today's list with far-future end dates is still a list of survivors."""
    days = pd.bdate_range("2021-01-01", periods=520)
    names = [f"NSE:A{i:02d}" for i in range(50)]
    bars = pd.concat(
        pd.DataFrame(
            {"instrument_id": n, "session": days, "open": 1.0, "high": 1.0, "low": 1.0}
        ).assign(close=1.0, volume=1.0)
        for n in names
    )
    members = pd.DataFrame(
        {"instrument_id": names, "start": days[0], "end": pd.Timestamp("2099-01-01")}
    )
    gone = pd.DataFrame(
        {"instrument_id": names[:5], "last_session": "2099-01-01", "terminal_price": 1.0}
    )
    data = MarketData(
        bars=bars,
        members=members,
        delistings=gone,
        kind=DataKind.SAMPLE,
        source="test",
        point_in_time_universe=True,
    )
    assert "looks biased" in data.survivorship_warning()


def test_cutting_the_data_keeps_a_suspended_member_without_bars():
    data = _two_stocks(OPEN_DAYS)
    extra = {"instrument_id": "NSE:HALT", "start": OPEN_DAYS[0], "end": pd.NaT}
    members = pd.concat([data.members, pd.DataFrame([extra])])
    held = replace(data, members=members, suspended=frozenset({"NSE:HALT"}))
    cut = held.truncated(OPEN_DAYS[4].date())
    assert "NSE:HALT" in set(cut.members["instrument_id"])
    assert cut.sessions[-1] == OPEN_DAYS[4]
