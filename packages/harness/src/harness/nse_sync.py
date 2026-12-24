"""Loads NSE's daily files, splits and bonuses into the store that ``BhavcopyProvider`` reads."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
from oq_data import bhavcopy, corporate_actions, storage
from oq_data.config import DataPaths, get_paths

from harness.market import ShareAction

Fetch = Callable[[str], bytes]


def has_session(day: date, paths: DataPaths | None = None) -> bool:
    file = _year_file(paths or get_paths(), day)
    if not file.exists():
        return False
    days = pd.to_datetime(pd.read_parquet(file, columns=["date"])["date"])
    return bool((days.dt.date == day).any())


def load_session(day: date, paths: DataPaths | None = None, fetch: Fetch | None = None) -> int:
    """Download the file of ``day`` and store it. Returns how many rows it has.

    Blocks. Raises when there is no file yet, NSE can't be reached or the file can't be read. The
    app reads the store all the time, so the year is written beside it and then put in its place.
    """
    paths = paths or get_paths()
    paths.ensure()
    # No cache: a page that NSE sent in place of the file must not be read again and again.
    rows = bhavcopy.download_bhavcopy(day, paths=paths, fetcher=fetch, use_cache=False)
    if rows.empty:
        raise ValueError(f"The NSE file for {day} holds no prices of shares.")
    file = _year_file(paths, day)
    with TemporaryDirectory(dir=paths.root, prefix="sync-") as folder:
        beside = DataPaths(Path(folder))
        new = _year_file(beside, day)
        new.parent.mkdir(parents=True)
        if file.exists():
            shutil.copyfile(file, new)
        written: int = storage.write_eod(rows, paths=beside)
        file.parent.mkdir(parents=True, exist_ok=True)
        os.replace(new, file)
    return written


def save_actions(
    actions: Iterable[tuple[ShareAction, str]],
    paths: DataPaths | None = None,
    *,
    replace: bool = False,
) -> int:
    """Keep these too, each with its type, ``split`` or ``bonus``. Returns how many are stored.

    One for the same stock, day and type takes the place of the old one. ``replace`` forgets all
    the old ones, for when one was wrong.
    """
    paths = paths or get_paths()
    paths.ensure()
    rows = [[a.symbol, pd.Timestamp(a.ex_date), kind, a.ratio, 0.0] for a, kind in actions]
    frame = pd.DataFrame(rows, columns=corporate_actions.ACTION_SCHEMA)
    old = corporate_actions.load_actions(paths=paths)
    if len(old) and not replace:
        frame = pd.concat([old, frame], ignore_index=True)
    frame = frame.drop_duplicates(["symbol", "ex_date", "action_type"], keep="last")
    with TemporaryDirectory(dir=paths.root, prefix="sync-") as folder:
        beside = DataPaths(Path(folder))
        corporate_actions.save_actions(frame, paths=beside)
        os.replace(beside.corporate_actions, paths.corporate_actions)
    return len(frame)


def _year_file(paths: DataPaths, day: date) -> Path:
    folder: Path = paths.eod_equity
    return folder / f"year={day.year}" / "data.parquet"
