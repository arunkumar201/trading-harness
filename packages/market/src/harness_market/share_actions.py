"""Splits and bonuses of one exchange, in a small CSV file that a person can read and correct.

``StoredHistory`` applies them to the raw prices each time it reads. Dividends are left out: prices
stay what a share was worth, and only the count of shares changes.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable
from datetime import date
from pathlib import Path

import pandas as pd
from harness.market import ShareAction, splits_and_bonuses
from oq_data.corporate_actions import ACTION_SCHEMA, empty_actions

_KEY = ["symbol", "ex_date", "action_type"]


class ShareActionFile:
    """Read again whenever the file changes, so another process may write it."""

    def __init__(self, folder: Path | str, exchange: str = "NSE") -> None:
        self.path = Path(folder) / "actions" / f"{exchange}.csv"
        self._lock = threading.Lock()

    def stamp(self) -> tuple[int, int] | None:
        """Cheap to ask, and different after any change."""
        try:
            found = self.path.stat()
        except FileNotFoundError:
            return None
        return found.st_mtime_ns, found.st_size

    def frame(self) -> pd.DataFrame:
        if self.stamp() is None:
            empty: pd.DataFrame = empty_actions()
            return empty
        # A stock may be called NA or NULL.
        rows = pd.read_csv(self.path, dtype={"symbol": str}, keep_default_na=False)
        if list(rows.columns) != ACTION_SCHEMA:
            raise ValueError(f"{self.path} must have the columns {', '.join(ACTION_SCHEMA)}.")
        rows["ex_date"] = pd.to_datetime(rows["ex_date"], format="%Y-%m-%d")
        return rows

    def add(self, rows: pd.DataFrame) -> int:
        """Keep these too. A row for the same stock, day and type replaces the old one.

        Returns how many are new or changed."""
        rows = rows[ACTION_SCHEMA].copy()
        rows = rows[rows["action_type"].isin(["split", "bonus"]) & (rows["ratio"] > 0)]
        rows["ex_date"] = pd.to_datetime(rows["ex_date"]).dt.normalize()
        with self._lock:
            old = self.frame()
            merged = pd.concat([old, rows], ignore_index=True) if len(old) else rows
            merged = merged.drop_duplicates(_KEY, keep="last").sort_values(_KEY)
            before = set(old.itertuples(index=False, name=None))
            changed = sum(row not in before for row in merged.itertuples(index=False, name=None))
            if changed:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                part = self.path.with_suffix(".part")
                merged.to_csv(part, index=False, date_format="%Y-%m-%d")
                part.replace(self.path)
            return changed

    def add_actions(self, actions: Iterable[tuple[ShareAction, str]]) -> int:
        """Each with its type, ``split`` or ``bonus``."""
        rows = [[a.symbol, pd.Timestamp(a.ex_date), kind, a.ratio, 0.0] for a, kind in actions]
        return self.add(pd.DataFrame(rows, columns=ACTION_SCHEMA)) if rows else 0

    def between(self, start: date, end: date) -> list[ShareAction]:
        return [a for a in splits_and_bonuses(self.frame()) if start <= a.ex_date <= end]


__all__ = ["ShareActionFile"]
