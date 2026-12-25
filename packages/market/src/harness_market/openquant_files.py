"""Brings the prices that ``oq sync`` once saved into the one store that the app reads. Run it once:

``python -m harness_market --import-openquant ~/.openquant --out data/market``
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd
from oq_data.config import get_paths
from oq_data.corporate_actions import load_actions

from harness_market.ids import InstrumentId
from harness_market.providers.exchange_files import NseDailySource
from harness_market.session import IST, OPEN
from harness_market.share_actions import ShareActionFile
from harness_market.store import BarStore
from harness_market.types import TimeBar, price

_FIELDS = ["open", "high", "low", "close"]


@dataclass(frozen=True, slots=True)
class Imported:
    bars: int
    left_out: int
    """Rows without a full, possible price."""
    actions: int


def import_openquant(source: Path | str | None, out: Path | str) -> Imported:
    """Safe to repeat. A price that the store already has from the exchange's file stays."""
    paths = get_paths(source)
    store = BarStore(out, synthetic=False)
    bars = left_out = 0
    for file in sorted(paths.eod_equity.glob("year=*/data.parquet")):
        rows = pd.read_parquet(file)
        rows = rows[rows["series"].isin(["EQ", "BE"])].drop_duplicates(["date", "symbol"])
        whole = rows.dropna(subset=[*_FIELDS, "volume"])
        fits = (
            (whole["low"] > 0)
            & (whole["low"] <= whole[["open", "close"]].min(axis=1))
            & (whole["high"] >= whole[["open", "close"]].max(axis=1))
        )
        good = whole[fits]
        left_out += len(rows) - len(good)
        first, last = (good["date"].min(), good["date"].max()) if len(good) else (None, None)
        if first is None or last is None:
            continue
        have = {(b.instrument, b.start) for b in store.read("1d", None, first.date(), last.date())}
        new = [bar for bar in _bars(good) if (bar.instrument, bar.start) not in have]
        bars += store.write(new)
    actions = ShareActionFile(out).add(load_actions(paths=paths))
    return Imported(bars, left_out, actions)


def _bars(rows: pd.DataFrame) -> list[TimeBar]:
    columns = [rows[name].tolist() for name in ("symbol", "date", *_FIELDS, "volume")]
    return [
        TimeBar(
            instrument=InstrumentId.of(symbol, "NSE"),
            interval="1d",
            start=datetime.combine(day.date(), OPEN, IST),
            open=_exact(opened),
            high=_exact(high),
            low=_exact(low),
            close=_exact(close),
            volume=int(volume),
            source=NseDailySource.name,
        )
        for symbol, day, opened, high, low, close, volume in zip(*columns, strict=True)
    ]


def _exact(value: float) -> Decimal:
    return price(round(value, 4))


__all__ = ["Imported", "import_openquant"]
