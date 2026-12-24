"""The instrument master: what each stock was on a given day.

Symbols, tick sizes, circuit bands and sectors change, so every record has dates. Using today's
values for a past day gives wrong backtests and wrong checks.
"""

from __future__ import annotations

import csv
import itertools
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, fields, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from harness.market import Instrument
from harness.tools import ToolError

from harness_market.ids import InstrumentId
from harness_market.session import IST


class UnknownInstrument(ToolError):
    """No such stock on that exchange."""


class NotYetListed(UnknownInstrument):
    pass


class Delisted(UnknownInstrument):
    """Not tradable on that day: delisted or in a gap."""


class Renamed(UnknownInstrument):
    def __init__(self, message: str, new_symbol: str) -> None:
        super().__init__(message)
        self.new_symbol = new_symbol


@dataclass(frozen=True, slots=True)
class InstrumentVersion:
    instrument_uid: str
    """Stays the same through a symbol change."""
    exchange: str
    symbol: str
    isin: str
    name: str
    series: str
    sector: str | None
    tick_size: Decimal
    lot_size: int
    circuit_band_pct: Decimal | None
    """None for no fixed band."""
    valid_from: date
    valid_to: date | None
    """The last day this record holds. None while it still does."""
    source: str
    closing_auction: bool = False
    available_at: datetime | None = None
    """When this system could first have known it. None means as ``valid_from`` began, in India."""

    def known_from(self) -> datetime:
        return self.available_at or datetime.combine(self.valid_from, time(), IST)

    def covers(self, day: date) -> bool:
        return self.valid_from <= day and (self.valid_to is None or day <= self.valid_to)

    def __str__(self) -> str:
        return (
            f"{self.exchange}:{self.symbol} ({self.instrument_uid}) "
            f"{self.valid_from} to {self.valid_to or 'now'}"
        )


# What a new exchange list can change. Ids and dates are ours.
_FACTS: tuple[str, ...] = (
    "symbol",
    "isin",
    "name",
    "series",
    "sector",
    "tick_size",
    "lot_size",
    "circuit_band_pct",
    "closing_auction",
)


class InstrumentMaster:
    def __init__(self, versions: Iterable[InstrumentVersion]) -> None:
        self.versions = sorted(versions, key=lambda v: (v.exchange, v.symbol, v.valid_from))
        self._by_symbol: dict[tuple[str, str], list[InstrumentVersion]] = {}
        self._by_uid: dict[tuple[str, str], list[InstrumentVersion]] = {}
        self._by_isin: dict[str, list[InstrumentVersion]] = {}
        for version in self.versions:
            if version.valid_to is not None and version.valid_to < version.valid_from:
                raise ValueError(f"This record ends before it starts: {version}")
            if version.tick_size <= 0 or version.lot_size < 1:
                raise ValueError(f"Tick and lot size must be positive: {version}")
            if version.available_at is not None and version.available_at.utcoffset() is None:
                raise ValueError(f"available_at needs a time zone: {version}")
            self._by_symbol.setdefault((version.exchange, version.symbol), []).append(version)
            self._by_uid.setdefault((version.exchange, version.instrument_uid), []).append(version)
            self._by_isin.setdefault(version.isin, []).append(version)
        for group in (*self._by_symbol.values(), *self._by_uid.values()):
            group.sort(key=lambda v: v.valid_from)
            for first, second in itertools.pairwise(group):
                if first.covers(second.valid_from):
                    raise ValueError(f"These two records overlap: {first} and {second}")

    def resolve(self, exchange: str, symbol: str, on: date) -> InstrumentVersion:
        symbol = symbol.strip().upper()
        versions = self._by_symbol.get((exchange, symbol))
        if not versions:
            raise UnknownInstrument(f"{exchange} has no stock called {symbol}.")
        for version in versions:
            if version.covers(on):
                return version
        if on < versions[0].valid_from:
            raise NotYetListed(f"{symbol} was not yet listed on {on}.")
        earlier = [v for v in versions if v.valid_from <= on][-1]
        for other in self._by_uid[exchange, earlier.instrument_uid]:
            if other.covers(on):
                raise Renamed(f"{symbol} was called {other.symbol} on {on}.", other.symbol)
        raise Delisted(f"{symbol} was not tradable on {on}.")

    def find(self, instrument: InstrumentId, on: date) -> InstrumentVersion | None:
        """Like ``resolve`` for the live path: no exception, no text."""
        for version in self._by_symbol.get((instrument.exchange, instrument.symbol), ()):
            if version.covers(on):
                return version
        return None

    def by_isin(self, isin: str, on: date) -> list[InstrumentVersion]:
        """One per exchange that lists it."""
        return [v for v in self._by_isin.get(isin, []) if v.covers(on)]

    def details(self, exchange: str, on: date) -> dict[str, Instrument]:
        """The core's instrument records, for ``StoredHistory``."""
        return {
            v.symbol: Instrument(
                symbol=v.symbol,
                name=v.name,
                sector=v.sector or "",
                exchange=v.exchange,
                isin=v.isin,
            )
            for v in self.versions
            if v.exchange == exchange and v.covers(on)
        }

    def apply_listing(
        self, exchange: str, listing: Sequence[InstrumentVersion], on: date
    ) -> InstrumentMaster:
        """A new exchange list takes effect on ``on``: changed and missing stocks are closed the
        day before, changed and new ones are opened. A stock is matched by ISIN, else by symbol
        (a face value change gives a new ISIN)."""
        live = [v for v in self.versions if v.exchange == exchange and v.valid_to is None]
        current = {v.instrument_uid: v for v in live}
        by_isin = {v.isin: v for v in current.values()}
        by_symbol = {v.symbol: v for v in current.values()}
        isins = {row.isin for row in listing}
        replaced = {id(v) for v in live}
        kept = [v for v in self.versions if id(v) not in replaced]
        matched: set[str] = set()
        for row in listing:
            old = by_isin.get(row.isin)
            if old is None:
                candidate = by_symbol.get(row.symbol)
                old = candidate if candidate is not None and candidate.isin not in isins else None
            if old is None:
                kept.append(replace(row, exchange=exchange, valid_from=on, valid_to=None))
                continue
            matched.add(old.instrument_uid)
            if all(getattr(old, f) == getattr(row, f) for f in _FACTS):
                kept.append(old)
                continue
            kept.append(_closed(old, on))
            kept.append(
                replace(
                    row,
                    instrument_uid=old.instrument_uid,
                    exchange=exchange,
                    valid_from=on,
                    valid_to=None,
                )
            )
        kept += [_closed(v, on) for uid, v in current.items() if uid not in matched]
        return InstrumentMaster(kept)

    @classmethod
    def from_csv(cls, path: Path | str) -> InstrumentMaster:
        versions = []
        with Path(path).open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            wanted = {f.name for f in fields(InstrumentVersion)} - {"available_at"}
            if missing := wanted - set(reader.fieldnames or ()):
                raise ValueError(f"{path} lacks the columns {', '.join(sorted(missing))}.")
            for number, row in enumerate(reader, 2):
                try:
                    versions.append(_from_row(row))
                except (ValueError, InvalidOperation) as error:
                    raise ValueError(f"{path}, line {number}: {error}") from None
        return cls(versions)

    def to_csv(self, path: Path | str) -> None:
        with Path(path).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, [f.name for f in fields(InstrumentVersion)])
            writer.writeheader()
            for version in self.versions:
                row = {k: "" if v is None else v for k, v in asdict(version).items()}
                writer.writerow(row)


def _closed(version: InstrumentVersion, on: date) -> InstrumentVersion:
    if on <= version.valid_from:
        raise ValueError(f"A list dated {on} can't change a record that starts then: {version}")
    return replace(version, valid_to=on - timedelta(days=1))


def _from_row(row: dict[str, str]) -> InstrumentVersion:
    band = row["circuit_band_pct"].strip()
    until = row["valid_to"].strip()
    known = (row.get("available_at") or "").strip()  # files from before this column lack it
    available_at = datetime.fromisoformat(known) if known else None
    return InstrumentVersion(
        instrument_uid=row["instrument_uid"].strip(),
        exchange=row["exchange"].strip().upper(),
        symbol=row["symbol"].strip().upper(),
        isin=row["isin"].strip().upper(),
        name=row["name"].strip(),
        series=row["series"].strip().upper(),
        sector=row["sector"].strip() or None,
        tick_size=Decimal(row["tick_size"]),
        lot_size=int(row["lot_size"]),
        circuit_band_pct=Decimal(band) if band else None,
        valid_from=date.fromisoformat(row["valid_from"]),
        valid_to=date.fromisoformat(until) if until else None,
        source=row["source"].strip(),
        closing_auction=row["closing_auction"].strip().lower() == "true",
        available_at=available_at,
    )


class NamesFile:
    """Each stock's name, sector and ISIN, for ``StoredHistory``, from the list beside the prices.

    ``python -m harness_market.real_data names`` writes it. It is read again when it changes.
    """

    def __init__(self, folder: Path | str, exchange: str = "NSE") -> None:
        self.path = Path(folder) / "instruments.csv"
        self._exchange = exchange
        self._read: tuple[tuple[int, int], dict[str, Instrument]] | None = None

    def details(self) -> dict[str, Instrument]:
        try:
            found = self.path.stat()
        except FileNotFoundError:
            return {}
        stamp = found.st_mtime_ns, found.st_size
        if self._read is None or self._read[0] != stamp:
            master = InstrumentMaster.from_csv(self.path)
            self._read = stamp, master.details(self._exchange, datetime.now(IST).date())
        return self._read[1]
