"""Daily prices from the NSE and BSE end-of-day files (bhavcopy).

Every price is read from the file's own text, never through a float. A bad row is set aside with
a reason and the good ones go on. Prices are raw: corporate actions are applied on reading.

Downloading is off until the caller passes ``fetch``. Nobody has checked the exchanges' terms of
use for these files yet; do that before using ``http_fetch``. NSE's old format stopped on
8 July 2024 (NSE circular 62424). The BSE address comes from third-party code, so check it
against BSE before relying on it.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import logging
import re
import time
import zipfile
import zlib
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import ClassVar, Literal

import httpx

from harness_market.ids import InstrumentId
from harness_market.session import IST, OPEN, CalendarGap, MarketCalendar
from harness_market.types import TimeBar, price

log = logging.getLogger(__name__)

UDIFF_FROM = date(2024, 7, 8)
ISIN = re.compile(r"IN[A-Z0-9]{9}[0-9]")
_PRICES = ("open", "high", "low", "close")

# our name -> column name, for the two layouts
_UDIFF = {
    "day": "TradDt",
    "kind": "FinInstrmTp",
    "code": "FinInstrmId",
    "isin": "ISIN",
    "symbol": "TckrSymb",
    "series": "SctySrs",
    "open": "OpnPric",
    "high": "HghPric",
    "low": "LwPric",
    "close": "ClsPric",
    "volume": "TtlTradgVol",
}
_LEGACY = {
    "isin": "ISIN",
    "symbol": "SYMBOL",
    "series": "SERIES",
    "open": "OPEN",
    "high": "HIGH",
    "low": "LOW",
    "close": "CLOSE",
    "volume": "TOTTRDQTY",
    "day": "TIMESTAMP",
}

Fetch = Callable[[str], bytes]
"""Returns the file at an address. Raises ``FileNotFoundError`` when there is none."""


class FileFormatError(ValueError):
    """The file is damaged or no longer looks as expected."""


@dataclass(frozen=True, slots=True)
class RejectedRow:
    line: int
    symbol: str
    reason: str


@dataclass(frozen=True)
class DailyFile:
    """What one day's file gave, and where it came from."""

    exchange: str
    day: date
    status: Literal["ok", "closed", "missing", "failed"]
    url: str = ""
    sha256: str | None = None
    available_at: datetime | None = None
    """When we fetched it, so a backtest can't know a price earlier than we did."""
    bars: list[TimeBar] = field(default_factory=list)
    isins: dict[InstrumentId, str] = field(default_factory=dict)
    rejected: list[RejectedRow] = field(default_factory=list)
    error: str = ""
    """Why a ``failed`` day could not be read."""
    absent: list[InstrumentId] = field(default_factory=list)
    """Wanted stocks an ``ok`` file gave no price for."""


def http_fetch(timeout: float = 30.0) -> Fetch:
    """A plain downloader. Check the exchange's terms before using it."""

    def fetch(url: str) -> bytes:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; trading-harness)", "Accept": "*/*"}
        response = httpx.get(url, headers=headers, timeout=timeout, follow_redirects=True)
        if response.status_code == 404:
            raise FileNotFoundError(url)
        response.raise_for_status()
        return response.content

    return fetch


class _ExchangeFiles:
    exchange: ClassVar[str]
    name: ClassVar[str]
    synthetic = False
    adjusted = False
    dated_rows = True
    """Each file names its day, so its rows are proof of a session even if our list disagrees."""

    def __init__(
        self,
        fetch: Fetch,
        *,
        series: Collection[str] | None = None,
        known_isins: Collection[str] | None = None,
        calendar: MarketCalendar | None = None,
        delay: float = 1.0,
        clock: Callable[[], datetime] = lambda: datetime.now(IST),
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._fetch = fetch
        self._series = None if series is None else frozenset(series)
        self._known = None if known_isins is None else frozenset(known_isins)
        self._calendar = calendar or MarketCalendar()
        self._delay = delay
        self._clock = clock
        self._sleep = sleep
        self._fetched = False
        self.reports: list[DailyFile] = []
        """One per day of the last ``daily`` call, so missing days and bad rows are visible."""

    def url(self, day: date) -> str:
        raise NotImplementedError

    def _symbol(self, row: dict[str, str]) -> str:
        return row["symbol"]

    def day(self, day: date) -> DailyFile:
        try:
            shut = not self._calendar.is_trading_day(day)
        except CalendarGap:  # no holiday list for that year: only the file can tell
            shut = day.weekday() >= 5
        # A weekday the list calls a holiday is still asked for, because lists can be wrong.
        if day > self._clock().astimezone(IST).date() or (shut and day.weekday() >= 5):
            return DailyFile(self.exchange, day, "closed" if shut else "missing")
        url = self.url(day)
        if self._fetched:
            self._sleep(self._delay)
        self._fetched = True
        try:
            blob = self._fetch(url)
        except FileNotFoundError:
            return DailyFile(self.exchange, day, "closed" if shut else "missing", url)
        bars, isins, rejected = self._parse(file_text(blob), day)
        return DailyFile(
            self.exchange,
            day,
            "ok",
            url,
            hashlib.sha256(blob).hexdigest(),
            self._clock(),
            bars,
            isins,
            rejected,
        )

    def daily(self, instruments: Sequence[InstrumentId], start: date, end: date) -> list[TimeBar]:
        wanted = {i for i in instruments if i.exchange == self.exchange}
        self.reports = []
        out: list[TimeBar] = []
        errors: list[Exception] = []
        day = start
        while wanted and day <= end:
            try:
                report = self.day(day)
            except (FileFormatError, httpx.HTTPError, OSError) as error:
                log.warning("market_day_failed source=%s day=%s reason=%s", self.name, day, error)
                errors.append(error)
                report = DailyFile(self.exchange, day, "failed", error=str(error))
            if report.status == "ok":
                found = [bar for bar in report.bars if bar.instrument in wanted]
                report.absent.extend(sorted(wanted - {bar.instrument for bar in found}))
                out += found
            self.reports.append(report)
            day += timedelta(days=1)
        if errors and not any(r.status == "ok" for r in self.reports):
            raise errors[0]
        return sorted(out, key=lambda b: (b.instrument, b.start))

    def _parse(
        self, text: str, day: date
    ) -> tuple[list[TimeBar], dict[InstrumentId, str], list[RejectedRow]]:
        lines = csv.reader(io.StringIO(text))
        header = [name.strip() for name in next(lines, [])]
        layout = _UDIFF if "TckrSymb" in header else _LEGACY
        if missing := [column for column in layout.values() if column not in header]:
            raise FileFormatError(f"The {self.exchange} file lacks the column {missing[0]}.")
        where = {ours: header.index(theirs) for ours, theirs in layout.items()}
        bars: dict[InstrumentId, TimeBar] = {}
        isins: dict[InstrumentId, str] = {}
        rejected: list[RejectedRow] = []
        twice: set[InstrumentId] = set()
        for number, cells in enumerate(lines, 2):
            if not any(cells):
                continue
            if len(cells) < len(header):
                rejected.append(RejectedRow(number, "", "incomplete row"))
                continue
            row = {ours: cells[at].strip() for ours, at in where.items()}
            if row.get("kind", "STK") != "STK":
                continue
            if self._series is not None and row["series"] not in self._series:
                continue
            if _file_day(row["day"]) != day:
                raise FileFormatError(f"Asked for {day} but the file is for {row['day']}.")
            try:
                bar = self._bar(row, day)
            except ValueError as error:
                rejected.append(RejectedRow(number, row["symbol"], str(error)))
                continue
            if bar.instrument in bars:
                twice.add(bar.instrument)
                rejected.append(RejectedRow(number, row["symbol"], "listed twice"))
                continue
            bars[bar.instrument] = bar
            isins[bar.instrument] = row["isin"]
        # Which of two rows is right can't be known, so neither is used.
        for instrument in twice:
            del bars[instrument], isins[instrument]
        return list(bars.values()), isins, rejected

    def _bar(self, row: dict[str, str], day: date) -> TimeBar:
        instrument = InstrumentId.of(self._symbol(row), self.exchange)
        if not ISIN.fullmatch(row["isin"]):
            raise ValueError("no valid ISIN")
        if self._known is not None and row["isin"] not in self._known:
            raise ValueError("ISIN is not in the instrument list")
        opened, high, low, close = (price(row[f]) for f in _PRICES)
        if min(opened, high, low, close) <= 0:
            raise ValueError("a price is not positive")
        if not (low <= min(opened, close) and max(opened, close) <= high):
            raise ValueError("open or close is outside low to high")
        volume = int(row["volume"])
        if volume < 0:
            raise ValueError("volume is negative")
        return TimeBar(
            instrument=instrument,
            interval="1d",
            start=datetime.combine(day, OPEN, IST),
            open=opened,
            high=high,
            low=low,
            close=close,
            volume=volume,
            source=self.name,
        )


def _file_day(text: str) -> date | None:
    """The day a row names: ``2024-07-08`` in the new layout, ``05-JUL-2024`` in the old."""
    for layout in ("%Y-%m-%d", "%d-%b-%Y"):
        try:
            return datetime.strptime(text, layout).date()
        except ValueError:
            pass
    return None


def nse_file_day(blob: bytes) -> date:
    """The day of an NSE price file that someone saved, read from its first row."""
    lines = csv.reader(io.StringIO(file_text(blob)))
    header = [name.strip() for name in next(lines, [])]
    row = dict(zip(header, (cell.strip() for cell in next(lines, [])), strict=False))
    if row.get("Src", "NSE") != "NSE":  # BSE uses the same columns
        raise FileFormatError("This price file is not of NSE.")
    day = _file_day(row.get(_UDIFF["day"]) or row.get(_LEGACY["day"], ""))
    if day is None:
        raise FileFormatError("This is not an NSE daily price file.")
    return day


def file_text(blob: bytes) -> str:
    """The CSV text of a downloaded file, plain, zipped or gzipped."""
    try:
        if blob[:2] == b"\x1f\x8b":
            blob = gzip.decompress(blob)
        elif blob[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(blob)) as archive:
                names = [n for n in archive.namelist() if n.lower().endswith(".csv")]
                if not names:
                    raise FileFormatError("The archive holds no CSV file.")
                blob = archive.read(names[0])
        text = blob.decode("utf-8-sig")
    except (OSError, EOFError, zlib.error, zipfile.BadZipFile, UnicodeDecodeError) as error:
        raise FileFormatError(f"The file is damaged: {error}") from None
    if text.lstrip().startswith("<"):
        raise FileFormatError("The exchange sent a web page instead of the file.")
    return text


class NseDailySource(_ExchangeFiles):
    exchange = "NSE"
    name = "nse_bhavcopy"

    def __init__(self, fetch: Fetch, *, series: Collection[str] = ("EQ", "BE"), **options) -> None:  # type: ignore[no-untyped-def]
        super().__init__(fetch, series=series, **options)

    def url(self, day: date) -> str:
        if day >= UDIFF_FROM:
            return (
                "https://nsearchives.nseindia.com/content/cm/"
                f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
            )
        month = f"{day:%b}".upper()
        return (
            "https://nsearchives.nseindia.com/content/historical/EQUITIES/"
            f"{day:%Y}/{month}/cm{day:%d}{month}{day:%Y}bhav.csv.zip"
        )


class BseDailySource(_ExchangeFiles):
    """Instruments are BSE scrip codes (``BSE:500325``), as Yahoo's ``.BO`` form uses."""

    exchange = "BSE"
    name = "bse_bhavcopy"

    def url(self, day: date) -> str:
        if day < UDIFF_FROM:
            raise ValueError(f"BSE files are read from {UDIFF_FROM} on, not {day}.")
        return (
            "https://www.bseindia.com/download/BhavCopy/Equity/"
            f"BhavCopy_BSE_CM_0_0_0_{day:%Y%m%d}_F_0000.CSV"
        )

    def _symbol(self, row: dict[str, str]) -> str:
        return row.get("code") or row["symbol"]
