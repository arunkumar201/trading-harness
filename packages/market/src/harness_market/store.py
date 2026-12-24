"""Bar history in Parquet, kept apart by sample or real and by raw or adjusted.

A file is never changed after it is written, and every write that changes something publishes a
new dataset version (see ``manifest``), so any earlier version can still be read. Daily bars are
one file a year, written again in full on a change. Minute bars arrive all day, so each write adds
a small file and costs only as much as what it adds; ``compact`` merges them later. Reading merges
everything with one rule (see ``_wins``), so repeating a write changes no bar.
"""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Collection, Iterable, Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pyarrow as pa  # type: ignore[import-untyped]  # ships no types
import pyarrow.compute as pc  # type: ignore[import-untyped]  # ships no types
import pyarrow.parquet as pq  # type: ignore[import-untyped]  # ships no types
from harness.domain import Clock

from harness_market.corporate_actions import finished_at
from harness_market.ids import InstrumentId
from harness_market.manifest import DataFile, Manifests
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
_ROWS_PER_GROUP = 20_000
"""Rows are sorted by instrument, so a read of a few instruments skips the other groups."""
_Key = tuple[str, datetime]


class BarStore:
    def __init__(
        self,
        root: Path | str,
        *,
        synthetic: bool,
        adjusted: bool = False,
        clock: Clock = lambda: datetime.now(UTC),
    ) -> None:
        self.synthetic = synthetic
        self.adjusted = adjusted
        self._kind = f"{'sample' if synthetic else 'real'}/{'adjusted' if adjusted else 'raw'}"
        self.root = Path(root) / self._kind
        self._clock = clock
        self._lock = threading.Lock()
        self._manifests: dict[str, Manifests] = {}

    def write(self, bars: Iterable[TimeBar]) -> int:
        """Returns how many rows were written. For daily bars, only new or changed ones.

        The bars of one interval become one new version, or none of them does.
        """
        groups: dict[str, dict[str, list[TimeBar]]] = {}
        for bar in bars:
            if not self.synthetic and Flag.SYNTHETIC in bar.flags:
                raise ValueError("Sample bars can't go into the store of real prices.")
            day = bar.start.astimezone(IST).date()
            period = f"{day.year:04d}" if bar.interval == "1d" else day.isoformat()
            groups.setdefault(bar.interval, {}).setdefault(period, []).append(bar)
        written = 0
        with self._lock:
            for interval, periods in groups.items():
                dataset = self._dataset(interval)
                added: list[DataFile] = []
                removed: list[DataFile] = []
                with dataset.writing():
                    for period, new in periods.items():
                        if interval != "1d":
                            added.append(dataset.add(f"parts/{period}", period, _parquet(new)))
                            written += len(new)
                            continue
                        old = [f for f in self._files("1d") if f.period == period]
                        rows = _load(dataset, old, "1d")
                        if changed := sum(_merge(rows, bar) for bar in new):
                            merged = [rows[k] for k in sorted(rows)]
                            added.append(dataset.add(period, period, _parquet(merged)))
                            removed += old
                            written += changed
                    if added:
                        dataset.publish(added, removed, self._clock())
        return written

    def read(
        self,
        interval: str,
        instruments: Collection[InstrumentId] | None = None,
        start: date | None = None,
        end: date | None = None,
        *,
        version: str | None = None,
    ) -> list[TimeBar]:
        """Oldest first, by instrument. ``start`` and ``end`` are IST dates, both included.

        Without a ``version`` this reads the newest. To know which one that is, ask
        ``dataset_version`` first and pass the answer here.
        """
        return _bars(self.read_table(interval, instruments, start, end, version=version), interval)

    def read_as_of(
        self,
        interval: str,
        at: datetime,
        instruments: Collection[InstrumentId] | None = None,
        start: date | None = None,
        end: date | None = None,
    ) -> list[TimeBar]:
        """The bars finished by ``at``, with the values they had then. In the order of ``read``.

        A bar's first stored value counts as known when the bar finished, or a history loaded
        today would show nothing to a past day. A changed value counts from when it was stored.
        A change stored before versions had a time counts from the next version that has one.
        """
        if at.utcoffset() is None:
            raise ValueError("at must carry a time zone.")
        today = at.astimezone(IST).date()
        end = today if end is None else min(end, today)
        dataset = self._dataset(interval)
        versions = dataset.versions()
        known = 0  # the newest version surely published by ``at``
        for number, (_, published) in enumerate(versions):
            if published is not None and published > at:
                break
            if published is not None:
                known = number
        found: dict[_Key, TimeBar] = {}
        seen: set[str] = set()
        # shortcut: reads each later version that touches these days, about 250 for a day early
        # in a year that was stored daily. Keep first values in a file of their own if it is slow.
        for version, _ in versions[known:]:
            files = {f.path for f in dataset.files(version) if _overlaps(f.period, start, end)}
            if files <= seen:
                continue
            seen |= files
            for bar in self.read(interval, instruments, start, end, version=version):
                found.setdefault((str(bar.instrument), bar.start), bar)
        return [found[key] for key in sorted(found) if finished_at(found[key]) <= at]

    def read_table(
        self,
        interval: str,
        instruments: Collection[InstrumentId] | None = None,
        start: date | None = None,
        end: date | None = None,
        *,
        version: str | None = None,
    ) -> pa.Table:
        """The same rows as ``read``, as an Arrow table with exact prices. Far faster for many."""
        dataset = self._dataset(interval)
        files = self._files(interval) if version is None else dataset.files(version)
        rows = _filter(instruments, start, end)
        periods: dict[str, list[pa.Table]] = {}
        for file in files:
            if _overlaps(file.period, start, end):
                path = dataset.folder / file.path
                table = pq.read_table(path, schema=_SCHEMA, filters=rows, partitioning=None)
                periods.setdefault(file.period, []).append(table)
        tables = [pa.concat_tables(t) for t in periods.values()]
        if interval != "1d":  # a year's file holds each bar once, a small file may not
            tables = [_winners(t) for t in tables]
        table = pa.concat_tables(tables) if tables else _SCHEMA.empty_table()
        return table.sort_by([("instrument", "ascending"), ("start", "ascending")])

    def daily_frame(self, *, version: str | None = None) -> pd.DataFrame:
        """Every daily bar as one frame with float prices, read without building objects."""
        table = self.read_table("1d", version=version)
        for name in ("open", "high", "low", "close"):
            column = table.column(name).cast(pa.float64())
            table = table.set_column(table.schema.get_field_index(name), name, column)
        frame: pd.DataFrame = table.to_pandas()
        # The cast alone can give 106.85000000000001 for a stored 106.8500.
        prices = ["open", "high", "low", "close"]
        frame[prices] = frame[prices].round(_PRICE.scale)
        # A stock and a day are on many rows, so each is worked out once.
        for into, place, of in (("exchange", 0, "instrument"), ("symbol", 2, "instrument")):
            parts = {name: name.partition(":")[place] for name in frame[of].unique()}
            frame[into] = frame[of].map(parts).astype(str)
        rows, starts = pd.factorize(frame["start"])
        days = pd.DatetimeIndex(starts).tz_convert(IST).tz_localize(None).normalize()
        frame["date"] = days.take(rows)
        return frame

    def compact(self, interval: str, day: date) -> None:
        """Merge one day's small files into one. Run it after the market closes.

        The small files stay on disk, because older versions are made of them.
        """
        period = day.isoformat()
        dataset = self._dataset(interval)
        with self._lock:
            if not dataset.folder.exists():
                return
            with dataset.writing():
                parts = [f for f in self._files(interval) if f.period == period]
                if len(parts) < 2:
                    return
                rows = _load(dataset, parts, interval)
                merged = [rows[k] for k in sorted(rows)]
                whole = dataset.add(period, period, _parquet(merged))
                dataset.publish([whole], parts, self._clock())

    def dataset_version(self, interval: str) -> str:
        """The newest version: the hash of the manifest that lists its files. Cheap to ask.

        It names the files, so ``compact`` gives a new one although no bar changes.
        """
        return self._dataset(interval).newest()

    def verify(self) -> int:
        """Check the hash of every file of every version. Raises ``DamagedStore`` naming what is
        wrong. Returns how many data files were checked."""
        if not self.root.exists():
            return 0
        intervals = sorted(p.name for p in self.root.iterdir() if p.is_dir())
        return sum(self._dataset(interval).verify() for interval in intervals)

    def stamp(self, interval: str) -> str:
        """Cheap to ask, and different after any write. For caches."""
        return self.dataset_version(interval)

    def version(self, interval: str) -> str:
        """A short hash of the bars alone, the same however they are split into files. Reading an
        old version needs ``dataset_version`` instead."""
        digest = hashlib.sha256()
        for bar in self.read(interval):
            digest.update(repr(sorted(_row(bar).items())).encode())
        return digest.hexdigest()[:16]

    def _dataset(self, interval: str) -> Manifests:
        new = Manifests(self.root / interval, f"{self._kind}/{interval}")
        return self._manifests.setdefault(interval, new)

    def _files(self, interval: str) -> tuple[DataFile, ...]:
        dataset = self._dataset(interval)
        return dataset.files(dataset.newest())


def _wins(new: tuple[bool, bool, int], old: tuple[bool, bool, int]) -> bool:
    """Each is (derived, gap, revision). The exchange's own bar beats one built from minutes.
    Otherwise a higher or equal revision replaces, except that a bar with a gap never replaces a
    whole one: after a restart the service has only part of the minutes it came back into."""
    (new_derived, new_gap, new_revision), (old_derived, old_gap, old_revision) = new, old
    if new_derived != old_derived:
        return old_derived
    if new_gap and not old_gap:
        return False
    return new_revision >= old_revision


def _rank(bar: TimeBar) -> tuple[bool, bool, int]:
    return Flag.DERIVED in bar.flags, Flag.GAP in bar.flags, bar.revision


def _merge(rows: dict[_Key, TimeBar], bar: TimeBar) -> bool:
    key = (str(bar.instrument), bar.start.astimezone(UTC))
    old = rows.get(key)
    if old is not None and (not _wins(_rank(bar), _rank(old)) or _row(bar) == _row(old)):
        return False
    rows[key] = bar
    return True


def _winners(table: pa.Table) -> pa.Table:
    """The rows left when each is merged into the ones before it."""
    keys = zip(
        table["instrument"].to_pylist(), table["start"].cast(pa.int64()).to_pylist(), strict=True
    )
    flags = [text.split(",") for text in table["flags"].to_pylist()]
    ranks = [
        (Flag.DERIVED in held, Flag.GAP in held, revision)
        for held, revision in zip(flags, table["revision"].to_pylist(), strict=True)
    ]
    best: dict[tuple[str, int], int] = {}
    for new, key in enumerate(keys):
        old = best.setdefault(key, new)
        if _wins(ranks[new], ranks[old]):
            best[key] = new
    return table.take(pa.array(best.values(), pa.int64()))


def _overlaps(period: str, start: date | None, end: date | None) -> bool:
    year = len(period) == 4
    first = date(int(period), 1, 1) if year else date.fromisoformat(period)
    last = date(int(period), 12, 31) if year else first
    return not (start and last < start) and not (end and first > end)


def _filter(
    instruments: Collection[InstrumentId] | None, start: date | None, end: date | None
) -> pc.Expression | None:
    """The part of a read that Parquet does itself."""
    wanted = []
    if instruments is not None:
        names = pa.array([str(i) for i in instruments], pa.string())
        wanted.append(pc.field("instrument").isin(names))
    # Dates at the far ends mean no limit, and have no day before or after them.
    if start and start > date.min:
        wanted.append(pc.field("start") >= _midnight(start))
    if end and end < date.max:
        wanted.append(pc.field("start") < _midnight(end + timedelta(days=1)))
    both = None
    for one in wanted:
        both = one if both is None else both & one
    return both


def _midnight(day: date) -> pa.Scalar:
    return pa.scalar(
        datetime.combine(day, time(), IST).astimezone(UTC), _SCHEMA.field("start").type
    )


def _load(dataset: Manifests, files: Sequence[DataFile], interval: str) -> dict[_Key, TimeBar]:
    """For writing a merged file. Checks the hashes, so damage never gets a fresh hash."""
    rows: dict[_Key, TimeBar] = {}
    for file in files:
        data = pa.BufferReader(dataset.read_checked(file))
        for bar in _bars(pq.read_table(data, schema=_SCHEMA), interval):
            _merge(rows, bar)
    return rows


def _bars(table: pa.Table, interval: str) -> list[TimeBar]:
    names = {n: InstrumentId(n) for n in table["instrument"].unique().to_pylist()}
    flags = {
        text: frozenset(Flag(f) for f in text.split(",") if f)
        for text in table["flags"].unique().to_pylist()
    }
    # Many bars share a start, and turning one into a datetime is slow.
    moments = table["start"].unique()
    starts = dict(zip(moments.cast(pa.int64()).to_pylist(), moments.to_pylist(), strict=True))
    table = table.set_column(1, "start", table["start"].cast(pa.int64()))
    columns = [table[name].to_pylist() for name in _SCHEMA.names]
    return [
        TimeBar(names[n], interval, starts[at], o, h, lo, c, volume, source, revision, flags[text])
        for n, at, o, h, lo, c, volume, revision, text, source in zip(*columns, strict=True)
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


def _parquet(bars: list[TimeBar]) -> bytes:
    table = pa.Table.from_pylist([_row(b) for b in bars], schema=_SCHEMA)
    out = pa.BufferOutputStream()
    pq.write_table(table, out, row_group_size=_ROWS_PER_GROUP)
    data: bytes = out.getvalue().to_pybytes()
    return data
