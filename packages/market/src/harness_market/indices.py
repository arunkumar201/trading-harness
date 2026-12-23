"""Who was in an index on a given day, and how much of that history is known.

Testing today's members on old years leaves out every company that failed, which makes results
look better. So each membership has dates, and ``available_at`` says when it was public.

No list comes with this package. The index owner's terms of use (niftyindices.com, read on
23 December 2026) don't allow copying its lists without written permission, so load a file you
have the right to use.
"""

from __future__ import annotations

import csv
import itertools
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass, fields
from datetime import date, datetime
from pathlib import Path
from typing import Any

from harness.domain import Coverage, IndexMembers

from harness_market.ids import InstrumentId
from harness_market.session import IST


@dataclass(frozen=True, slots=True)
class IndexMembership:
    """One stay of one stock in an index.

    To change a record, add another with the same index, instrument and ``valid_from`` and a later
    ``available_at``. Both are kept, and a query sees the newest it could have known. A symbol
    change ends one record and starts another.
    """

    index: str
    instrument: InstrumentId
    valid_from: date
    valid_to: date | None
    """The last day in the index. None while no end is known."""
    available_at: datetime
    """When this could first have been known, usually when the index owner announced it."""
    source: str
    withdrawn: bool = False
    """The announcement was taken back: this stay never happened."""

    def covers(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_to is None or day <= self.valid_to)

    def __str__(self) -> str:
        return f"{self.instrument} in {self.index} {self.valid_from} to {self.valid_to or 'now'}"


@dataclass(frozen=True, slots=True)
class IndexSpan:
    """Days, both included, for which the records hold every member and every announced change."""

    index: str
    first: date
    last: date
    source: str


class IndexHistory:
    def __init__(self, records: Iterable[IndexMembership], spans: Iterable[IndexSpan] = ()) -> None:
        self.records = sorted(
            records, key=lambda r: (_name(r.index), r.instrument, r.valid_from, r.available_at)
        )
        self.spans = sorted(spans, key=lambda s: (_name(s.index), s.first))
        self._records: dict[str, dict[InstrumentId, list[IndexMembership]]] = {}
        self._spans: dict[str, list[IndexSpan]] = {}
        for span in self.spans:
            if span.last < span.first:
                raise ValueError(f"This span ends before it starts: {span}")
            _need_source(span.source, span)
            self._spans.setdefault(_name(span.index), []).append(span)
        for record in self.records:
            if record.valid_to is not None and record.valid_to < record.valid_from:
                raise ValueError(f"This record ends before it starts: {record}")
            if record.available_at.utcoffset() is None:
                raise ValueError(f"available_at needs a time zone: {record}")
            _need_source(record.source, record)
            stocks = self._records.setdefault(_name(record.index), {})
            stocks.setdefault(record.instrument, []).append(record)
        for stocks in self._records.values():
            for group in stocks.values():
                _check(group)

    def index_members(self, index: str, on: date, known_at: datetime) -> IndexMembers:
        """The members on ``on``, from what was available at ``known_at``."""
        if known_at.utcoffset() is None:
            raise ValueError("known_at needs a time zone.")
        name = _name(index)
        found = [
            record
            for group in self._records.get(name, {}).values()
            for record in _known(group, known_at)
            if record.covers(on)
        ]
        spans = self._spans.get(name, [])
        # A day still to come can change until it is there.
        whole = on <= known_at.astimezone(IST).date() and any(
            span.first <= on <= span.last for span in spans
        )
        coverage = Coverage.COMPLETE if whole else Coverage.PARTIAL
        return IndexMembers(
            index=name,
            on=on,
            known_at=known_at,
            members=tuple(sorted(record.instrument for record in found)),
            coverage=coverage if found else Coverage.NONE,
            first_covered=min((span.first for span in spans), default=None),
            sources=tuple(sorted({record.source for record in found})),
        )

    @classmethod
    def from_csv(cls, records: Path | str, spans: Path | str | None = None) -> IndexHistory:
        """Two files with the fields of ``IndexMembership`` and ``IndexSpan`` as columns. Without
        ``spans`` no day counts as complete."""
        members = _read(records, IndexMembership, _record)
        return cls(members, _read(spans, IndexSpan, _span) if spans else ())

    def to_csv(self, records: Path | str, spans: Path | str) -> None:
        for path, kind, rows in (
            (records, IndexMembership, self.records),
            (spans, IndexSpan, self.spans),
        ):
            with Path(path).open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, [f.name for f in fields(kind)])
                writer.writeheader()
                writer.writerows(asdict(row) for row in rows)


def _known(group: list[IndexMembership], at: datetime) -> list[IndexMembership]:
    """One stock's records as they stood at ``at``. Sorted input: newest last."""
    newest = {r.valid_from: r for r in group if r.available_at <= at}
    return [r for r in newest.values() if not r.withdrawn]


def _check(group: list[IndexMembership]) -> None:
    """At no moment may two stays of one stock overlap, or one stay have two records."""
    for first, second in itertools.pairwise(group):
        if (first.valid_from, first.available_at) == (second.valid_from, second.available_at):
            raise ValueError(f"Two records became available together: {first} and {second}")
    for at in {r.available_at for r in group}:
        for first, second in itertools.pairwise(_known(group, at)):
            if first.covers(second.valid_from):
                raise ValueError(f"These two records overlap: {first} and {second}")


def _name(index: str) -> str:
    return " ".join(index.split()).upper()


def _need_source(source: str, what: object) -> None:
    if not source.strip():
        raise ValueError(f"source must not be empty: {what}")


def _read[T](path: Path | str, kind: type[Any], make: Callable[[dict[str, str]], T]) -> Iterator[T]:
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if missing := {f.name for f in fields(kind)} - set(reader.fieldnames or ()):
            raise ValueError(f"{path} lacks the columns {', '.join(sorted(missing))}.")
        for number, row in enumerate(reader, 2):
            try:
                yield make({k: (v or "").strip() for k, v in row.items() if k is not None})
            except ValueError as error:
                raise ValueError(f"{path}, line {number}: {error}") from None


def _record(row: dict[str, str]) -> IndexMembership:
    withdrawn = row["withdrawn"].lower()
    if withdrawn not in ("true", "false", ""):
        raise ValueError(f"withdrawn must be true or false, not {row['withdrawn']!r}")
    return IndexMembership(
        index=row["index"],
        instrument=InstrumentId(row["instrument"]),
        valid_from=date.fromisoformat(row["valid_from"]),
        valid_to=date.fromisoformat(row["valid_to"]) if row["valid_to"] else None,
        available_at=datetime.fromisoformat(row["available_at"]),
        source=row["source"],
        withdrawn=withdrawn == "true",
    )


def _span(row: dict[str, str]) -> IndexSpan:
    return IndexSpan(
        index=row["index"],
        first=date.fromisoformat(row["first"]),
        last=date.fromisoformat(row["last"]),
        source=row["source"],
    )
