from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from harness.market import BhavcopyProvider, SyntheticProvider
from harness_market import MarketIndex, sample_index
from pydantic import ValidationError

DAY = date(2026, 12, 18)


def level(**changes: Any) -> dict[str, Any]:
    at = datetime(2026, 12, 18, 10, tzinfo=UTC)
    return {
        **{"date": DAY, "open": 100, "high": 104, "low": 99, "close": 103},
        **{"available_at": at, **changes},
    }


def index(**changes: Any) -> MarketIndex:
    made = {"symbol": "INDEX:SAMPLE", "name": "Sample Market Index", "source": "Made up"}
    return MarketIndex.model_validate({**made, "synthetic": True, "levels": [level()], **changes})


def test_the_sample_index_is_the_average_price_of_the_sample_stocks() -> None:
    provider = SyntheticProvider(end=DAY)
    found = sample_index(provider)
    closes = [provider.bars(i.symbol)[0][-1].close for i in provider.instruments()]
    newest = found.levels[-1]
    assert newest.close == pytest.approx(sum(closes) / len(closes), abs=0.005)
    assert (newest.date, newest.available_at) == (DAY, datetime(2026, 12, 18, 10, tzinfo=UTC))
    assert found.synthetic and found.name.startswith("Sample ")


def test_a_new_session_leaves_past_levels_as_they_were() -> None:
    before = {i.date: i for i in sample_index(SyntheticProvider(end=DAY)).levels}
    after = sample_index(SyntheticProvider(end=date(2026, 12, 21))).levels
    assert after[-1].date > DAY
    assert [i for i in after if i.date <= DAY] == [before[i.date] for i in after if i.date <= DAY]


def test_an_index_can_be_stored_and_read_back() -> None:
    assert MarketIndex.model_validate_json(index().model_dump_json()) == index()


def test_there_is_no_sample_index_beside_real_prices() -> None:
    with pytest.raises(ValueError, match="only for sample prices"):
        sample_index(BhavcopyProvider())


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"symbol": "INDEX:NIFTY50"}, "never by a real index's name"),
        ({"name": "NIFTY 50"}, "never by a real index's name"),
        ({"symbol": "SAMPLE"}, "pattern"),
        ({"source": ""}, "source"),
        ({"levels": [level(), level()]}, "one a day"),
        ({"levels": [level(high=102)]}, "between its low and high"),
        ({"levels": [level(close=0)]}, "greater than 0"),
        ({"levels": [level(available_at=datetime(2026, 12, 18))]}, "time zone"),
    ],
)
def test_what_an_index_refuses(changes: dict[str, Any], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        index(**changes)
