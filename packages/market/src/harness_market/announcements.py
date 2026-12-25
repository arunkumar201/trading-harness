"""What companies told NSE, from the files that ``oq sync-announcements`` saves.

Nothing is downloaded here. With no file there is a small made-up set about the demo companies, or,
beside real prices, nothing and a line that says so.
``category``, ``subject`` and ``attachment`` are untrusted text.
"""

from __future__ import annotations

import datetime as dt
import heapq
import threading
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Annotated

import pandas as pd
from harness.tools import ToolUnavailable
from oq_data.config import DataPaths, get_paths
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from harness_market.session import IST

SYMBOL = r"^[A-Z0-9&_-]{1,32}$"

_COLUMNS = ["date", "symbol", "category", "subject", "attachment"]
NOT_LOADED = "No company announcements are loaded yet."
_OLD_DAYS = 7  # longer than any run of holidays


def _one_line(value: object) -> object:
    return " ".join(value.split()) if isinstance(value, str) else value


def _no_link(value: object) -> object:
    return None if value in ("", "-") else value


class Announcement(BaseModel):
    """One announcement. The file holds the day it was made, not the time."""

    model_config = ConfigDict(frozen=True)

    date: dt.date = Field(ge=dt.date(1990, 1, 1))
    symbol: str = Field(pattern=SYMBOL)
    category: Annotated[str, BeforeValidator(_one_line)] = Field(max_length=200)
    subject: Annotated[str, BeforeValidator(_one_line)] = Field(min_length=1, max_length=1000)
    attachment: Annotated[str | None, BeforeValidator(_no_link)] = Field(
        max_length=500, pattern=r"^https://([a-z0-9-]+\.)*nseindia\.com/[\w./%-]*$"
    )


@dataclass(frozen=True, slots=True)
class Announcements:
    """One company's announcements, newest first."""

    items: list[Announcement]
    source: str
    as_of: dt.datetime
    synthetic: bool
    rejected: int
    """Rows of the whole file that could not be used."""
    issues: list[str]
    loaded: bool = True
    """False when there is no file, and so nothing to show."""


@dataclass(frozen=True, slots=True)
class AnnouncementFeed:
    """What several companies announced, newest first."""

    items: list[Announcement]
    more: bool
    """Whether older ones were left out."""
    source: str
    as_of: dt.datetime
    synthetic: bool
    rejected: int
    issues: list[str]
    loaded: bool = True


@dataclass(frozen=True, slots=True)
class _Known:
    since: dt.datetime
    item: Announcement


@dataclass(frozen=True, slots=True)
class _Loaded:
    stamp: tuple[tuple[Path, int, int], ...]
    written: dt.datetime
    rows: dict[str, list[_Known]]  # by symbol, newest first
    rejected: int
    synthetic: bool = False


class AnnouncementStore:
    """Reads the yearly files, and reads them again after they change."""

    def __init__(
        self,
        paths: DataPaths | None = None,
        *,
        clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
        samples: bool = True,
    ) -> None:
        """``samples`` is False beside real prices: made-up news never stands next to them."""
        self._samples = samples
        self._paths = paths or get_paths()
        self._clock = clock
        self._lock = threading.Lock()
        self._cached: _Loaded | None = None

    def read(self, symbol: str, at: dt.datetime | None = None) -> Announcements:
        """What ``symbol`` had announced by ``at``. None, or a moment still to come, means now."""
        at = self._moment(at)
        loaded = self._load()
        return Announcements(
            items=[known.item for known in loaded.rows.get(symbol, []) if known.since <= at],
            source=_source(loaded),
            as_of=min(loaded.written, at).astimezone(IST),
            synthetic=loaded.synthetic,
            rejected=loaded.rejected,
            issues=_issues(loaded, at),
            loaded=_is_loaded(loaded),
        )

    def newest(
        self, symbols: Iterable[str] | None = None, at: dt.datetime | None = None, *, limit: int
    ) -> AnnouncementFeed:
        """The newest ``limit`` of these companies together. None means every company."""
        at = self._moment(at)
        loaded = self._load()
        names = loaded.rows if symbols is None else dict.fromkeys(symbols)
        # Each company's rows are newest first, so its first ``limit + 1`` are all it can add.
        known = (
            row.item
            for name in names
            for row in islice((k for k in loaded.rows.get(name, []) if k.since <= at), limit + 1)
        )
        # The same day in the same order every time: nlargest keeps the order of equal ones.
        found = heapq.nlargest(limit + 1, known, key=lambda item: item.date)
        return AnnouncementFeed(
            items=found[:limit],
            more=len(found) > limit,
            source=_source(loaded),
            as_of=min(loaded.written, at).astimezone(IST),
            synthetic=loaded.synthetic,
            rejected=loaded.rejected,
            issues=_issues(loaded, at),
            loaded=_is_loaded(loaded),
        )

    def _moment(self, at: dt.datetime | None) -> dt.datetime:
        now = self._clock()
        if at is None:
            return now
        if at.utcoffset() is None:
            raise ValueError("at needs a time zone.")
        return min(at, now)

    def _load(self) -> _Loaded:
        try:
            files = sorted(self._paths.announcements.glob("year=*/data.parquet"))
            if not files:
                now = self._clock()
                return _sample(now) if self._samples else _Loaded((), now, {}, 0)
            stamp = tuple((f, s.st_mtime_ns, s.st_size) for f in files for s in (f.stat(),))
            with self._lock:
                if self._cached is None or self._cached.stamp != stamp:
                    self._cached = _read(stamp)
                return self._cached
        except (OSError, ValueError, KeyError) as error:  # Arrow's errors are ValueErrors
            raise ToolUnavailable(
                "Company announcements can't be read right now. An admin needs to load them again."
            ) from error


def _read(stamp: tuple[tuple[Path, int, int], ...]) -> _Loaded:
    # shortcut: every row is kept in memory, about 250,000 a year; read by symbol if that is much
    rows: defaultdict[str, list[_Known]] = defaultdict(list)
    rejected = 0
    for path, mtime_ns, _ in stamp:
        written = _moment(mtime_ns)
        frame = pd.read_parquet(path)[_COLUMNS]
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.strftime("%Y-%m-%d")
        for raw in frame.to_dict("records"):
            try:
                item = Announcement.model_validate(raw)
            except ValidationError:
                rejected += 1
                continue
            if item.date > written.date():  # nobody had announced it yet
                rejected += 1
                continue
            rows[item.symbol].append(_Known(min(day_end(item.date), written), item))
    for known in rows.values():
        known.sort(key=lambda k: k.item.date, reverse=True)
    return _Loaded(stamp, max(_moment(ns) for _, ns, _ in stamp), dict(rows), rejected)


def _moment(mtime_ns: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(mtime_ns / 1e9, IST)


def day_end(day: dt.date) -> dt.datetime:
    """The file has no time of day, so an announcement counts as public from the end of its day,
    or from when the file that holds it was written if that was earlier."""
    return dt.datetime.combine(day, dt.time.max, IST)


def _source(loaded: _Loaded) -> str:
    return "Sample announcements (made up)" if loaded.synthetic else "NSE announcements"


def _is_loaded(loaded: _Loaded) -> bool:
    return bool(loaded.stamp) or loaded.synthetic


def _issues(loaded: _Loaded, at: dt.datetime) -> list[str]:
    if not _is_loaded(loaded):
        return [NOT_LOADED]
    out = []
    if loaded.synthetic:
        out.append("These announcements are made-up samples. No company said this.")
    # Each stock's rows are newest first, so the first known one is enough.
    firsts = (next((k for k in rows if k.since <= at), None) for rows in loaded.rows.values())
    newest = max((k.item.date for k in firsts if k), default=None)
    if newest is None:
        out.append("There is no announcement from before this moment.")
    elif (at.astimezone(IST).date() - newest).days > _OLD_DAYS:
        out.append(f"The newest announcement loaded is from {newest}.")
    if loaded.rejected:
        out.append(f"Announcements left out because they could not be read: {loaded.rejected}.")
    return out


# Days before today, symbol, category, subject. All invented.
_SAMPLES = (
    (1, "ZELQORA", "Press Release", "Wins a five-year cloud contract"),
    (2, "VAULTORA", "Board Meeting", "Board to consider quarterly results"),
    (3, "ZELQORA", "General Updates", "Schedule of a meeting with analysts"),
    (4, "ZELQORA", "Board Meeting", "Board to consider an interim dividend"),
    (6, "AUSHVERA", "Press Release", "Plant inspection closed with no observations"),
)


def _sample(now: dt.datetime) -> _Loaded:
    """A few invented rows, dated just before today."""
    today = now.astimezone(IST).date()
    rows: defaultdict[str, list[_Known]] = defaultdict(list)
    for days, symbol, category, subject in _SAMPLES:
        day = today - dt.timedelta(days=days)
        item = Announcement(
            date=day, symbol=symbol, category=category, subject=subject, attachment=None
        )
        rows[symbol].append(_Known(day_end(day), item))
    midnight = dt.datetime.combine(today, dt.time(), IST)
    return _Loaded((), midnight, dict(rows), 0, synthetic=True)
