"""The one place that says where the prices of the app come from, in every process."""

from __future__ import annotations

from pathlib import Path

from harness.market import MarketDataProvider, SyntheticProvider
from harness_market import BarStore, ListNames, NamesFile, ShareActionFile, StoredHistory


def price_provider(kind: str, folder: Path) -> MarketDataProvider:
    """``folder`` is where the worker keeps the daily prices that it collects."""
    if kind != "bhavcopy":
        return SyntheticProvider()
    return StoredHistory(
        BarStore(folder, synthetic=False),
        actions=ShareActionFile(folder),
        instruments=NamesFile(folder),
        names=ListNames(folder),  # the synced list fills blank names
    )


__all__ = ["price_provider"]
