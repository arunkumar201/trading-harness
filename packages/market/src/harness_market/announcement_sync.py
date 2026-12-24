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
    # No cache: more is announced during the day, and an error page must not be read again.
    rows = announcements.download_announcements(day, paths=paths, fetcher=fetch, use_cache=False)
    if rows.empty:
        return 0
    file = _year_file(paths, day)
    with TemporaryDirectory(dir=paths.root, prefix="sync-") as folder:
        beside = DataPaths(Path(folder))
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
