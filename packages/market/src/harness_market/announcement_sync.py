"""Loads one day's company announcements into the files that ``AnnouncementStore`` reads."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from oq_data import announcements
from oq_data.config import DataPaths, get_paths


def load_announcements(
    day: date, paths: DataPaths | None = None, fetch: Callable[[str], bytes] | None = None
) -> int:
    """Download what companies told NSE on ``day`` and store it. Returns how many rows there are.

    Blocks. Raises when NSE can't be reached or its answer can't be read. Loading a day again adds
    only what is new. The app reads the files all the time, so the year is written beside its file
    and then put in its place.
    """
    paths = paths or get_paths()
    paths.ensure()
    file = _year_file(paths, day)
    with TemporaryDirectory(dir=paths.root, prefix="sync-") as folder:
        beside = DataPaths(Path(folder))
        beside.ensure()
        # No cache, and none left behind: more is announced during the day, and ``oq
        # sync-announcements`` must not read a partial answer or an error page from here.
        rows = announcements.download_announcements(
            day, paths=beside, fetcher=fetch, use_cache=False
        )
        if rows.empty:
            return 0
        new = _year_file(beside, day)
        new.parent.mkdir(parents=True)
        if file.exists():
            shutil.copyfile(file, new)
        written: int = announcements.write_announcements(rows, paths=beside)
        file.parent.mkdir(parents=True, exist_ok=True)
        os.replace(new, file)
    return written


def _year_file(paths: DataPaths, day: date) -> Path:
    folder: Path = paths.announcements
    return folder / f"year={day.year}" / "data.parquet"
