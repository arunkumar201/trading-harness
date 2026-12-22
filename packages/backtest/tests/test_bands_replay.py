from datetime import date
from decimal import Decimal as D

import pytest
from harness.market import SyntheticProvider
from harness.tools import ToolError
from harness_backtest import BandRow, PriceBands, ReplayProvider

START = date(2024, 7, 1)


def test_band_changes_by_date_and_rounds_to_the_tick() -> None:
    bands = PriceBands(
        [BandRow("A", date(2025, 1, 1), D("0.05")), BandRow("A", date(2025, 6, 1), None)]
    )
    assert bands.band("A", date(2024, 12, 31)) == D("0.20")
    assert bands.limits("A", date(2025, 3, 3), D("101.35")) == (D("96.30"), D("106.40"))
    assert bands.band("A", date(2025, 7, 1)) is None


def test_locked_only_blocks_the_side_with_no_counterparty() -> None:
    bands = PriceBands([BandRow("A", date(2025, 1, 1), D("0.10"))])
    day = date(2025, 2, 3)
    assert bands.locked("A", day, "BUY", D("110"), D("100"))
    assert not bands.locked("A", day, "SELL", D("110"), D("100"))
    assert bands.locked("A", day, "SELL", D("90"), D("100"))
    assert not bands.locked("A", day, "BUY", D("109.95"), D("100"))


def test_bands_load_from_csv(tmp_path) -> None:
    path = tmp_path / "bands.csv"
    path.write_text("symbol,valid_from,band_pct\nreliance,2025-01-01,\nabc,2025-01-01,5\n")
    bands = PriceBands.from_csv(path)
    assert bands.band("RELIANCE", date(2025, 2, 1)) is None
    assert bands.band("ABC", date(2025, 2, 1)) == D("0.05")


def test_replay_shows_nothing_after_its_day(source: SyntheticProvider) -> None:
    market = ReplayProvider(source, START)
    symbol = market.instruments()[0].symbol
    assert market.panel([symbol])["close"].index[-1].date() == START
    assert market.panel([symbol], end=date(2025, 6, 30))["close"].index[-1].date() == START
    assert market.bars(symbol)[0][-1].date == START
    with pytest.raises(ToolError):
        market.panel([symbol], start=date(2025, 1, 1))
    with pytest.raises(ValueError, match="back"):
        market.advance_to(date(2024, 1, 2))
