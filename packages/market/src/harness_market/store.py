"""Bar history in Parquet, kept apart by sample or real and by raw or adjusted.

Daily bars are one file a year, rewritten on a change. Minute bars arrive all day, so each write
adds a small file to that day's folder and costs only as much as what it adds; ``compact`` merges
them later. Reading merges everything with one rule (see ``_wins``), so repeating a write changes
nothing. There must be only one writing process per folder.
"""

from __future__ import annotations

import hashlib
import itertools
import os
import threading
import time
from collections.abc import Collection, Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pyarrow as pa  # type: ignore[import-untyped]  # ships no types
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # ships no types

from harness_market.ids import InstrumentId
from harness_market.session import IST
from harness_market.types import Flag, TimeBar

_PRICE = pa.decimal128(18, 4)
_SCHEMA = pa.schema(
    [
        ("instrument", pa.string()),
        ("start", pa.timestamp("us", tz="UTC")),
        ("open", _PRICE),
        ("high", _PRICE),
        ("low", _PRICE),
        ("close", _PRICE),
        ("volume", pa.int64()),
        ("revision", pa.int32()),
        ("flags", pa.string()),
        ("source", pa.string()),
    ]
)
_Key = tuple[str, datetime]


class BarStore:
    def __init__(self, root: Path | str, *, synthetic: bool, adjusted: bool = False) -> None:
        self.synthetic = synthetic
        self.adjusted = adjusted
        self.root = (
            Path(root) / ("sample" if synthetic else "real") / ("adjusted" if adjusted else "raw")
        )
        self._lock = threading.Lock()
        self._part = itertools.count()

    def write(self, bars: Iterable[TimeBar]) -> int:
        """Returns how many rows were written. For daily bars, only new or changed ones."""
        groups: dict[tuple[str, date], list[TimeBar]] = {}
        for bar in bars:
            if not self.synthetic and Flag.SYNTHETIC in bar.flags:
                raise ValueError("Sample bars can't go into the store of real prices.")
            day = bar.start.astimezone(IST).date()
            period = date(day.year, 1, 1) if bar.interval == "1d" else day
            groups.setdefault((bar.interval, period), []).append(bar)
        written = 0
        with self._lock:
            for (interval, period), new in groups.items():
                if interval == "1d":
                    written += self._update_year(period.year, new)
                else:
                    _save(self._new_part(interval, period), new)
                    written += len(new)
        return written

    def read(
        self,
        interval: str,
        instruments: Collection[InstrumentId] | None = None,
        start: date | None = None,
        end: date | None = None,
    ) -> list[TimeBar]:
        """Oldest first, by instrument. ``start`` and ``end`` are IST dates, both included."""
        for attempt in itertools.count(1):
            try:
                rows = self._merged(interval, instruments, start, end)
                break
            except FileNotFoundError:  # another process compacted while we read: list again
                if attempt == 5:
                    raise
        out = []
        for bar in rows.values():
            day = bar.start.astimezone(IST).date()
            if not (start and day < start) and not (end and day > end):
                out.append(bar)
        return sorted(out, key=lambda b: (b.instrument, b.start))

    def _merged(
        self,
        interval: str,
        instruments: Collection[InstrumentId] | None,
        start: date | None,
        end: date | None,
    ) -> dict[_Key, TimeBar]:
        rows: dict[_Key, TimeBar] = {}
        with self._lock:
            for path in self._files(interval):
                if interval != "1d":
                    day = date.fromisoformat(path.parent.name)
                    if (start and day < start) or (end and day > end):
                        continue
                for bar in _load(path, interval, instruments):
                    _merge(rows, bar)
        return rows

    def daily_frame(self) -> pd.DataFrame:
        """Every daily bar as one frame with float prices, read without building objects."""
        with self._lock:
            tables = [pq.read_table(p, partitioning=None) for p in self._files("1d")]
        table = pa.concat_tables(tables) if tables else _SCHEMA.empty_table()
        for name in ("open", "high", "low", "close"):
            column = table.column(name).cast(pa.float64())
            table = table.set_column(table.schema.get_field_index(name), name, column)
        frame: pd.DataFrame = table.to_pandas()
        # The cast alone can give 106.85000000000001 for a stored 106.8500.
        prices = ["open", "high", "low", "close"]
        frame[prices] = frame[prices].round(_PRICE.scale)
        parts = frame["instrument"].str.partition(":")
        frame["exchange"], frame["symbol"] = parts[0], parts[2]
        frame["date"] = frame["start"].dt.tz_convert(IST).dt.tz_localize(None).dt.normalize()
        return frame

    def compact(self, interval: str, day: date) -> None:
        """Merge one day's small files into one. Run it after the market closes."""
        with self._lock:
            parts = sorted((self.root / interval / day.isoformat()).glob("*.parquet"))
            if len(parts) < 2:
                return
            rows: dict[_Key, TimeBar] = {}
            for path in parts:
                for bar in _load(path, interval):
                    _merge(rows, bar)
            # Written before the old files go, so a crash in between only leaves repeats.
            _save(self._new_part(interval, day), [rows[k] for k in sorted(rows)])
            for path in parts:
                path.unlink()

    def stamp(self, interval: str) -> tuple[tuple[str, int, int], ...]:
        """Cheap to ask, and different after any write. For caches."""
        stats = [(path, path.stat()) for path in self._files(interval)]
        return tuple((str(path), s.st_mtime_ns, s.st_size) for path, s in stats)

    def version(self, interval: str) -> str:
        """Names this exact dataset. Any change to any bar gives a new one."""
        digest = hashlib.sha256()
        for bar in self.read(interval):
            digest.update(repr(sorted(_row(bar).items())).encode())
        return digest.hexdigest()[:16]

    def _files(self, interval: str) -> list[Path]:
        pattern = "*.parquet" if interval == "1d" else "*/*.parquet"
        return sorted((self.root / interval).glob(pattern))

    def _new_part(self, interval: str, day: date) -> Path:
        name = f"{time.time_ns():020d}-{next(self._part):06d}.parquet"
        return self.root / interval / day.isoformat() / name

    def _update_year(self, year: int, new: list[TimeBar]) -> int:
        path = self.root / "1d" / f"{year}.parquet"
        rows: dict[_Key, TimeBar] = {}
        for bar in _load(path, "1d") if path.exists() else []:
            _merge(rows, bar)
        changed = sum(_merge(rows, bar) for bar in new)
        if changed:
            _save(path, [rows[k] for k in sorted(rows)])
        return changed


def _wins(new: TimeBar, old: TimeBar) -> bool:
    """A higher or equal revision replaces, except that a bar with a gap never replaces a whole
    one: after a restart the service has only part of the minutes it came back into."""
    if Flag.GAP in new.flags and Flag.GAP not in old.flags:
        return False
    return new.revision >= old.revision


def _merge(rows: dict[_Key, TimeBar], bar: TimeBar) -> bool:
    key = (str(bar.instrument), bar.start.astimezone(UTC))
    old = rows.get(key)
    if old is not None and (not _wins(bar, old) or _row(bar) == _row(old)):
        return False
    rows[key] = bar
    return True


def _load(
    path: Path, interval: str, instruments: Collection[InstrumentId] | None = None
) -> list[TimeBar]:
    filters = None
    if instruments is not None:
        filters = [("instrument", "in", [str(i) for i in instruments])]
    table = pq.read_table(path, filters=filters, partitioning=None)
    return [
        TimeBar(
            instrument=InstrumentId(row["instrument"]),
            interval=interval,
            start=row["start"],
            open=row["open"],
            high=row["high"],
            low=row["low"],
            close=row["close"],
            volume=row["volume"],
            revision=row["revision"],
            flags=frozenset(Flag(f) for f in row["flags"].split(",") if f),
            source=row["source"],
        )
        for row in table.to_pylist()
    ]


def _row(bar: TimeBar) -> dict[str, str | int | Decimal | datetime]:
    return {
        "instrument": str(bar.instrument),
        "start": bar.start.astimezone(UTC),
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "close": bar.close,
        "volume": bar.volume,
        "revision": bar.revision,
        "flags": ",".join(sorted(bar.flags)),
        "source": bar.source,
    }


def _save(path: Path, bars: list[TimeBar]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist([_row(b) for b in bars], schema=_SCHEMA)
    temporary = path.with_suffix(".tmp")
    pq.write_table(table, temporary)
    os.replace(temporary, path)
