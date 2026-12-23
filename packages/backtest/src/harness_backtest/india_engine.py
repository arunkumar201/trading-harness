"""Adapter to the copied Vibe-Trading India engine (``vendor/vibe-trading``).

For research numbers only: the copy keeps money in floats, uses fixed charges and one 20%
circuit band. Paper trading and ``run_backtest`` use our own code.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any, Protocol

import pandas as pd
from backtest.engines.india_equity import IndiaEquityEngine
from harness.market import MarketDataProvider


class Signals(Protocol):
    def generate(self, data: Mapping[str, pd.DataFrame]) -> dict[str, pd.Series]:
        """Target weight from -1 to 1 for each symbol on each of its days."""
        ...


class _Loader:
    """The loader the copied engine asks for, fed from one of our data providers."""

    name = "harness"

    def __init__(self, provider: MarketDataProvider) -> None:
        self.provider = provider

    def fetch(
        self,
        codes: list[str],
        start_date: str,
        end_date: str,
        *,
        interval: str = "1D",
        fields: list[str] | None = None,
    ) -> dict[str, pd.DataFrame]:
        frames = {}
        for code in codes:
            bars, _ = self.provider.bars(
                code, date.fromisoformat(start_date), date.fromisoformat(end_date)
            )
            frames[code] = pd.DataFrame(
                {
                    field: [float(getattr(bar, field)) for bar in bars]
                    for field in ("open", "high", "low", "close", "volume")
                },
                index=pd.DatetimeIndex([bar.date for bar in bars], name="trade_date"),
            )
        return frames


def run_india_engine(
    provider: MarketDataProvider,
    symbols: list[str],
    signals: Signals,
    start: date,
    end: date,
    run_dir: Path,
) -> dict[str, Any]:
    """Run the copied engine on a provider's daily bars and write its files to ``run_dir``."""
    config = {
        "codes": symbols,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "source": "local",  # no network, not even for a benchmark
    }
    metrics: dict[str, Any] = IndiaEquityEngine(config).run_backtest(
        config, _Loader(provider), signals, run_dir, emit_metrics=False
    )
    return metrics
