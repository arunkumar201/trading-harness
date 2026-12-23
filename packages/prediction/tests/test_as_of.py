"""The features of a past moment from ``packages/market``'s ``AsOfView``. All prices are made up."""

from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import numpy as np
import pytest
from harness_market import (
    AsOfView,
    BarStore,
    IndexHistory,
    IndexMembership,
    IndexSpan,
    InstrumentId,
    InstrumentVersion,
    MarketCalendar,
    TimeBar,
)
from harness_market.corporate_actions import ActionType, CorporateAction
from harness_market.session import IST

from harness_prediction.as_of import closing_times, market_data
from harness_prediction.data import DataQualityError
from harness_prediction.features import FEATURES, build_features, compute
from harness_prediction.types import DataKind

DAYS = list(MarketCalendar().sessions(date(2025, 1, 1), date(2025, 5, 30)))
A, B, C, D = (InstrumentId(f"NSE:{name}") for name in ("ALPHA", "BETA", "GAMMA", "DELTA"))
FIRST = DAYS[0]


def evening(number):
    return datetime.combine(DAYS[number], datetime.min.time(), IST) + timedelta(hours=18)


def stay(who, first, last, known):
    until = None if last is None else DAYS[last]
    return IndexMembership("MADE UP", who, DAYS[first], until, known, "test")


LONG_AGO = datetime(2024, 12, 1, tzinfo=IST)
HISTORY = IndexHistory(
    [
        *(stay(who, 0, None, LONG_AGO) for who in (A, B, C)),
        stay(B, 0, 79, evening(75)),
        stay(C, 0, 69, evening(69)),
        stay(D, 80, None, evening(75)),
    ],
    [IndexSpan("MADE UP", FIRST, DAYS[95], "test")],
)
SPLIT = CorporateAction(
    instrument=A,
    type=ActionType.SPLIT,
    ex_date=DAYS[85],
    record_date=None,
    announced_at=evening(60),
    available_at=evening(60),
    source="test",
    ratio=(5, 1),
)


def listed(who, last=None):
    return InstrumentVersion(
        instrument_uid=who.symbol,
        exchange="NSE",
        symbol=who.symbol,
        isin="INE000A01003",
        name=who.symbol,
        series="EQ",
        sector=None,
        tick_size=Decimal("0.05"),
        lot_size=1,
        circuit_band_pct=None,
        valid_from=FIRST,
        valid_to=None if last is None else DAYS[last],
        source="test",
    )


MASTER = [listed(A), listed(B), listed(C, 69), listed(D)]


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    rng = np.random.default_rng(3)
    made = BarStore(tmp_path_factory.mktemp("bars"), synthetic=False)
    bars = []
    for who, first, last in ((A, 0, 95), (B, 0, 95), (C, 0, 69), (D, 78, 95)):
        price = 500.0
        for number in range(first, last + 1):
            opened, price = price, price * (1 + rng.normal(0, 0.01))
            split = 5 if who == A and number >= 85 else 1
            values = [opened, max(opened, price) * 1.004, min(opened, price) * 0.996, price]
            start = datetime.combine(DAYS[number], datetime.min.time(), IST)
            start += timedelta(hours=9, minutes=15)
            prices = (Decimal(f"{v / split:.2f}") for v in values)
            volume = int(rng.integers(50_000, 200_000)) * split
            bars.append(TimeBar(who, "1d", start, *prices, volume, "test"))
    made.write(bars)
    return made


def known(store, number, **changes):
    parts = {"prices": store, "instruments": MASTER, "actions": [SPLIT], "indices": HISTORY}
    return market_data(AsOfView(evening(number), **parts | changes), "made up", FIRST)


def test_training_and_a_past_view_give_the_same_values(store):
    """The later data has the split, a delisting and a new member. None of it may show."""
    later = build_features(known(store, 95))
    for number in (65, 84):
        row = later[later["session"] == np.datetime64(DAYS[number])].set_index("instrument_id")
        past = known(store, number)
        assert len(row) == {65: 3, 84: 1}[number]
        for spec in FEATURES.values():
            got = compute(spec, past)[row.index].to_numpy("float64", na_value=np.nan)
            # Adjusted prices are rounded to four places.
            np.testing.assert_allclose(got, row[spec.name], rtol=1e-3, atol=1e-5, err_msg=spec.key)


def test_the_universe_is_the_one_of_that_day(store):
    assert list(compute(FEATURES["ret_5"], known(store, 65)).index) == [str(A), str(B), str(C)]
    past = compute(FEATURES["ret_5"], known(store, 81))
    assert list(past.index) == [str(A), str(D)]
    assert past.isna().tolist() == [False, True]  # Delta has four bars
    data = known(store, 95)
    assert (data.kind, data.point_in_time_universe) == (DataKind.REAL, True)
    assert data.delistings["instrument_id"].tolist() == [str(C)]
    assert not known(store, 95, indices=IndexHistory(HISTORY.records)).point_in_time_universe


def test_what_would_corrupt_training_is_refused(store):
    with pytest.raises(DataQualityError, match="no list of the members"):
        market_data(AsOfView(evening(80), prices=store), "made up", FIRST)
    new_name = replace(listed(C), symbol="NEWGAMMA", valid_from=DAYS[70])
    with pytest.raises(DataQualityError, match="renamed to NEWGAMMA"):
        known(store, 80, instruments=[*MASTER, new_name])
    # Without the split the price fall would look like a crash.
    with pytest.raises(DataQualityError, match="unadjusted"):
        known(store, 90, actions=[])


def test_closing_times_follow_the_calendar():
    closed_at = closing_times(MarketCalendar())
    assert closed_at(date(2025, 1, 1)).strftime("%H:%M") == "15:30"
    assert closed_at(date(2026, 9, 1)).strftime("%H:%M") == "15:35"
    assert closed_at(date(2025, 10, 21)).hour < 15  # muhurat trading was in the afternoon
    with pytest.raises(ValueError, match="not a trading day"):
        closed_at(date(2025, 1, 26))
