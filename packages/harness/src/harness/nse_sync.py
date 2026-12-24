"""Loads one session's NSE file into the price store that ``BhavcopyProvider`` reads."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
from oq_data import bhavcopy, storage
from oq_data.config import DataPaths, get_paths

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


def _year_file(paths: DataPaths, day: date) -> Path:
    folder: Path = paths.eod_equity
    return folder / f"year={day.year}" / "data.parquet"
