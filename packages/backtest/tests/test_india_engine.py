from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from pathlib import Path

import pandas as pd
from harness.market import SyntheticProvider
from harness_backtest.india_engine import run_india_engine


class BuyAndHold:
    def generate(self, data: Mapping[str, pd.DataFrame]) -> dict[str, pd.Series]:
        return {code: pd.Series(1.0, index=frame.index) for code, frame in data.items()}


def test_the_copied_india_engine_runs_on_sample_data(
    source: SyntheticProvider, tmp_path: Path
) -> None:
    symbols = [i.symbol for i in source.instruments()[:2]]

    metrics = run_india_engine(
        source, symbols, BuyAndHold(), date(2025, 1, 1), date(2025, 6, 30), tmp_path
    )

    assert metrics["trade_count"] == 2  # one buy each, sold on the last day
    assert metrics["final_value"] > 0
    assert (tmp_path / "artifacts" / "trades.csv").is_file()
