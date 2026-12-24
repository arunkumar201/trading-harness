from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from harness.market import (
    BhavcopyProvider,
    MarketDataProvider,
    SyntheticProvider,
    UnknownSymbol,
    instruments_csv,
    market_overview,
)
from harness.testing import FrameProvider, frame
from harness.tools import ToolError
from oq_data import corporate_actions, storage
from oq_data.bhavcopy import parse_bhavcopy_blob
from oq_data.config import DataPaths

END = date(2026, 12, 21)
FIXTURES = Path(__file__).parents[3] / "vendor/openquant/oq-data/tests/fixtures"


def test_synthetic_shape(demo: SyntheticProvider) -> None:
    assert isinstance(demo, MarketDataProvider)
    instruments = demo.instruments()
    assert len(instruments) == 40
    assert len({i.sector for i in instruments}) == 8
    bars, meta = demo.bars("zelqora")
    assert 730 < len(bars) < 780  # three years, less the listed NSE holidays
    assert bars[-1].date == END == meta.as_of
    assert meta.synthetic
    assert all(b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high for b in bars)
    assert all(b.volume > 0 for b in bars)


def test_synthetic_is_repeatable_and_past_days_never_change(demo: SyntheticProvider) -> None:
    again = SyntheticProvider(end=END)
    longer = SyntheticProvider(end=date(2027, 3, 1))
    first = demo.bars("LOHTARA", start=date(2026, 1, 1))[0]
    assert first == again.bars("LOHTARA", start=date(2026, 1, 1))[0]
    assert first == longer.bars("LOHTARA", start=date(2026, 1, 1), end=END)[0]
    assert first != SyntheticProvider(seed=8, end=END).bars("LOHTARA", start=date(2026, 1, 1))[0]


def test_synthetic_stocks_share_a_market_move(demo: SyntheticProvider) -> None:
    close = demo.panel([i.symbol for i in demo.instruments()])["close"]
    corr = close.pct_change().corr().to_numpy()
    assert 0.1 < corr[~np.eye(40, dtype=bool)].mean() < 0.6


def test_unknown_symbol_suggests(demo: SyntheticProvider) -> None:
    with pytest.raises(UnknownSymbol, match="Did you mean ZELQORA"):
        demo.bars("ZELQORRA")
    with pytest.raises(UnknownSymbol, match="made-up"):
        demo.panel(["RELIANCE"])


def test_empty_range_is_a_plain_error(demo: SyntheticProvider) -> None:
    with pytest.raises(ToolError, match="no prices"):
        demo.bars("ZELQORA", end=date(2001, 1, 1))


def test_empty_store_says_who_can_load_it(tmp_path: Path) -> None:
    with pytest.raises(ToolError, match="Whoever runs this server can load them"):
        BhavcopyProvider(tmp_path).instruments()


def test_bhavcopy_fixture(tmp_path: Path) -> None:
    day = date(2024, 4, 1)
    blob = (FIXTURES / "BhavCopy_NSE_CM_0_0_0_20240401_F_0000.csv.zip").read_bytes()
    rows = parse_bhavcopy_blob(blob, day)
    storage.write_eod(rows, paths=DataPaths(tmp_path))
    provider = BhavcopyProvider(tmp_path)
    expected = rows[rows["series"] == "EQ"]
    instruments = provider.instruments()
    assert {i.symbol for i in instruments} == set(expected["symbol"])
    assert all(i.sector == "" and i.name == "" and i.isin for i in instruments)
    bars, meta = provider.bars(instruments[0].symbol)
    row = expected[expected["symbol"] == instruments[0].symbol].iloc[0]
    assert (bars[0].date, bars[0].close) == (day, row["close"])
    assert not meta.adjusted
    assert not meta.synthetic
    assert any("corporate actions" in issue for issue in meta.issues)
    overview = market_overview(provider)
    assert overview.breadth.advances == overview.breadth.declines == 0
    json.dumps(overview.model_dump(mode="json"), allow_nan=False)


def _store(root: Path, day: str, close: float) -> None:
    prices = dict.fromkeys(("open", "high", "low", "close", "prev_close"), close)
    row = {
        "date": pd.Timestamp(day),
        "symbol": "ACME",
        "isin": "INE0",
        "series": "EQ",
        **prices,
        "volume": 1000,
        "value": 1.0,
        "trades": 1,
    }
    storage.write_eod(pd.DataFrame([row]), paths=DataPaths(root))


def test_bhavcopy_adjusts_and_notices_new_files(tmp_path: Path) -> None:
    _store(tmp_path, "2024-01-02", 1000)
    _store(tmp_path, "2024-01-03", 200)
    provider = BhavcopyProvider(tmp_path)
    bars, meta = provider.bars("ACME")
    assert [b.close for b in bars] == [1000, 200]
    assert "1 x jump" in meta.issues
    split = corporate_actions.CorporateAction("ACME", date(2024, 1, 3), "split", ratio=5)
    corporate_actions.add_actions([split], paths=DataPaths(tmp_path))
    bars, meta = provider.bars("ACME")
    assert [b.close for b in bars] == [200, 200]
    assert [b.volume for b in bars] == [5000, 1000]
    assert meta.adjusted
    assert meta.issues == []
    _store(tmp_path, "2024-01-04", 210)
    assert provider.last_session() == date(2024, 1, 4)


def test_overview_numbers() -> None:
    provider = FrameProvider(
        frame({"A": [100, 110], "B": [100, 95], "C": [50, 50], "D": [100, float("nan")]})
    )
    overview = market_overview(provider)
    assert overview.breadth.model_dump() == {"advances": 1, "declines": 1, "unchanged": 1}
    assert [m.symbol for m in overview.movers.gainers] == ["A"]
    assert [m.symbol for m in overview.movers.losers] == ["B"]
    assert overview.movers.losers[0].change_pct == -5
    assert overview.sectors[0].members == 3
    assert [p.value for p in overview.index.points] == [100, 101.67]


def test_bhavcopy_keeps_the_traded_price_and_lists_splits(tmp_path: Path) -> None:
    _store(tmp_path, "2024-01-02", 1000.0)
    _store(tmp_path, "2024-01-03", 200.0)
    actions = [
        corporate_actions.CorporateAction("ACME", date(2024, 1, 3), "split", ratio=5),
        corporate_actions.CorporateAction("ACME", date(2024, 1, 3), "dividend", amount=2),
    ]
    corporate_actions.add_actions(actions, paths=DataPaths(tmp_path))
    provider = BhavcopyProvider(tmp_path)
    assert provider.raw_closes(["ACME"])["ACME"].tolist() == [1000, 200]
    found = provider.share_actions(["ACME"], date(2024, 1, 3), date(2024, 1, 3))
    assert [(a.symbol, a.ex_date, a.ratio) for a in found] == [("ACME", date(2024, 1, 3), 5)]
    assert provider.share_actions(["ACME"], date(2024, 1, 4), date(2024, 1, 5)) == []


def test_a_split_that_is_still_to_come_changes_no_price(tmp_path: Path) -> None:
    _store(tmp_path, "2024-01-02", 1000.0)
    coming = corporate_actions.CorporateAction("ACME", date(2024, 1, 3), "split", ratio=5)
    corporate_actions.add_actions([coming], paths=DataPaths(tmp_path))
    provider = BhavcopyProvider(tmp_path)
    assert [b.close for b in provider.bars("ACME")[0]] == [1000]
    _store(tmp_path, "2024-01-03", 200.0)
    assert [b.close for b in provider.bars("ACME")[0]] == [200, 200]


def test_a_split_leaves_the_other_stocks_alone(tmp_path: Path) -> None:
    rows = [
        {
            "date": pd.Timestamp(day),
            "symbol": symbol,
            "isin": "INE0",
            "series": "EQ",
            **dict.fromkeys(("open", "high", "low", "close", "prev_close"), close),
            "volume": 1000,
            "value": 1.0,
            "trades": 1,
        }
        for day, acme in (("2024-01-02", 1000.0), ("2024-01-03", 200.0))
        for symbol, close in (("ABLE", 50.0), ("ACME", acme), ("ZETA", 70.0))
    ]
    storage.write_eod(pd.DataFrame(rows), paths=DataPaths(tmp_path))
    split = corporate_actions.CorporateAction("ACME", date(2024, 1, 3), "split", ratio=5)
    corporate_actions.add_actions([split], paths=DataPaths(tmp_path))
    panel = BhavcopyProvider(tmp_path).panel(["ZETA", "ACME", "ABLE"])
    assert panel["close"].to_numpy().tolist() == [[70, 200, 50], [70, 200, 50]]
    assert panel["volume"].to_numpy().tolist() == [[1000, 5000, 1000], [1000, 1000, 1000]]


INSTRUMENTS = """exchange,symbol,name,sector,valid_from
NSE,ACME,Acme Old Ltd,,2020-01-01
NSE,ACME,Acme Ltd,Metals,2024-01-01
BSE,ACME,Not This One,Energy,2025-01-01
"""


def test_names_and_sectors_come_from_the_file_beside_the_prices(tmp_path: Path) -> None:
    _store(tmp_path, "2024-01-02", 1000.0)
    provider = BhavcopyProvider(tmp_path)
    assert provider.instruments()[0].name == ""
    file = instruments_csv(DataPaths(tmp_path))
    file.write_text(INSTRUMENTS)
    (acme,) = provider.instruments()
    assert (acme.symbol, acme.name, acme.sector) == ("ACME", "Acme Ltd", "Metals")
    file.write_text("symbol\nACME\n")
    with pytest.raises(ToolError, match="list of names"):
        provider.instruments()
