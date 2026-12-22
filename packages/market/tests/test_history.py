from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import cast

import pandas as pd
import pytest
from harness.connectors import MarketConnector
from harness.market import MarketDataProvider, SyntheticProvider, market_overview
from harness.tools import ToolRegistry
from harness_market import BarStore, Flag, InstrumentId, StoredHistory, TimeBar, backfill
from harness_market.providers import SampleSource, VibeSource
from harness_market.session import IST, OPEN
from market_support import DAY, INFY


def daily(
    day: date, close: int, revision: int = 0, flags: frozenset[Flag] = frozenset()
) -> TimeBar:
    value = Decimal(close)
    start = datetime.combine(day, OPEN, IST)
    return TimeBar(INFY, "1d", start, value, value, value, value, 100, "test", revision, flags)


def test_writing_twice_changes_nothing_and_revisions_win(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)
    bars = [daily(date(2026, 12, 18), 100), daily(DAY, 101)]
    assert store.write(bars) == 2
    before = store.version("1d")
    assert store.write(bars) == 0 and store.version("1d") == before
    assert store.write([daily(DAY, 110, revision=1)]) == 1
    assert store.write([daily(DAY, 90)]) == 0  # an older revision
    assert [b.close for b in store.read("1d")] == [100, 110]
    assert store.version("1d") != before
    assert store.read("1d", start=DAY, end=DAY)[0].close == 110


def test_sample_bars_are_refused_by_the_real_store(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)
    with pytest.raises(ValueError, match="Sample bars"):
        store.write([daily(DAY, 1, flags=frozenset({Flag.SYNTHETIC}))])


def test_splits_apply_only_once_their_date_has_passed(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)
    store.write([daily(date(2026, 12, 17), 1000), daily(date(2026, 12, 18), 1000), daily(DAY, 500)])
    actions = pd.DataFrame(
        [{"symbol": "INFY", "ex_date": DAY, "action_type": "split", "ratio": 2.0, "amount": 0.0}]
    )
    history = StoredHistory(store, actions=actions)
    bars, meta = history.bars("infy")
    assert [b.close for b in bars] == [500.0, 500.0, 500.0]
    assert meta.adjusted
    past, _ = history.bars("INFY", end=date(2026, 12, 18))
    assert [b.close for b in past] == [1000.0, 1000.0]
    # Raw prices on disk are untouched.
    assert store.read("1d")[0].close == 1000


async def test_stored_history_works_wherever_the_core_takes_a_provider(tmp_path: Path) -> None:
    source = SampleSource(SyntheticProvider(end=DAY, years=1))
    store = BarStore(tmp_path, synthetic=True, adjusted=True)
    start = date(2026, 10, 1)
    assert backfill(source, store, source.instruments(), start, DAY) > 0
    assert backfill(source, store, source.instruments(), start, DAY) == 0

    history = StoredHistory(store)
    assert isinstance(history, MarketDataProvider)
    assert history.last_session() == DAY
    assert market_overview(history).meta.synthetic
    registry = ToolRegistry()
    registry.register(MarketConnector(history))
    result = await registry.run("get_price_history", {"symbol": "ZELQORA", "days": 30})
    original, _ = source.provider.bars("ZELQORA", start=date(2026, 11, 21))
    assert result.data["bars"][-1]["close"] == original[-1].close


def test_backfill_refuses_a_mismatched_store(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="disagree"):
        backfill(SampleSource(), BarStore(tmp_path, synthetic=False), [], DAY, DAY)


class FakeLoader:
    """The shape of a Vibe-Trading loader's answer."""

    name = "yahoo"

    def __init__(self) -> None:
        self.asked: list[str] = []

    def fetch(
        self, codes: list[str], start_date: str, end_date: str, *, interval: str = "1D"
    ) -> dict[str, pd.DataFrame]:
        self.asked = codes
        frame = pd.DataFrame(
            {
                "open": [10.0, 10.0, float("nan")],
                "high": [11.0, 9.0, 11.0],
                "low": [9.0, 9.0, 9.0],
                "close": [10.5, 10.0, 10.0],
                "volume": [5.0, 5.0, 5.0],
            },
            index=pd.to_datetime(["2026-12-17", "2026-12-18", "2026-12-21"]),
        )
        return {code: frame for code in codes if code == "INFY.NS"}


def test_vibe_loader_rows_are_checked_before_use() -> None:
    loader = FakeLoader()
    source = VibeSource(loader, adjusted=True)
    bars = source.daily([INFY], date(2026, 12, 1), DAY)
    assert loader.asked == ["INFY.NS"]
    assert [(b.instrument, b.close) for b in bars] == [(INFY, Decimal("10.5"))]
    assert source.dropped_rows == 2  # high below open, and a missing price
    assert cast(str, source.name) == "vibe_yahoo"
    assert InstrumentId("NSE:INFY") in {b.instrument for b in bars}


def test_sample_source_ignores_real_tickers() -> None:
    names: Sequence[InstrumentId] = [INFY]
    assert SampleSource().daily(names, date(2026, 12, 1), DAY) == []


def test_paper_trading_reads_traded_prices_and_splits(tmp_path: Path) -> None:
    store = BarStore(tmp_path, synthetic=False)
    store.write([daily(date(2026, 12, 18), 1000), daily(DAY, 500)])
    actions = pd.DataFrame(
        [{"symbol": "INFY", "ex_date": DAY, "action_type": "split", "ratio": 2.0, "amount": 0.0}]
    )
    history = StoredHistory(store, actions=actions)
    assert history.raw_closes(["infy"])["INFY"].tolist() == [1000.0, 500.0]
    (split,) = history.share_actions(["INFY"], DAY, DAY)
    assert (split.symbol, split.ex_date, split.ratio) == ("INFY", DAY, 2.0)
    assert history.share_actions(["INFY"], date(2026, 12, 18), date(2026, 12, 18)) == []
