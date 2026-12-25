"""The real list of NSE and BSE shares: what a list file says, one record a share and exchange.

``download_list`` gets Upstox's public instrument files. ``read_list`` reads a file saved by hand:
the same Upstox files, NSE's ``EQUITY_L.csv`` and ``SME_EQUITY_L.csv``, or BSE's
``BSE_EQ_SCRIP_*.csv``. No real file has been read yet: the layouts follow the sources'
documents, so a file without an expected column is refused and the column is named.

Only shares are kept: an Indian ISIN that starts INE or IN9 and has 01 as characters 8 and 9.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import os
import tempfile
import zipfile
import zlib
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import httpx

from harness_market.ids import InstrumentId
from harness_market.list_files import _table
from harness_market.providers.exchange_files import (
    ISIN,
    Fetch,
    FileFormatError,
    RejectedRow,
    file_text,
)
from harness_market.session import IST

Board = Literal["main", "sme"]


@dataclass(frozen=True, slots=True)
class ListedShare:
    exchange: str
    """``NSE`` or ``BSE``."""
    ticker: str
    """As the exchange writes it. Empty if the file has none."""
    scrip_code: str | None
    """BSE's number for the share. None on NSE."""
    isin: str
    name: str
    series: str
    board: Board


@dataclass(frozen=True)
class ShareList:
    """The shares of one exchange, from one file."""

    exchange: str
    source: str
    file_date: date
    shares: list[ListedShare]
    rejected: list[RejectedRow] = field(default_factory=list)


UPSTOX_URLS = {
    exchange: f"https://assets.upstox.com/market-quote/instruments/exchange/{exchange}.json.gz"
    for exchange in ("NSE", "BSE")
}
MAX_DOWNLOAD = 50 * 1024 * 1024
MAX_UNPACKED = 300 * 1024 * 1024
NAMES_FILE = "names.csv"

# The series and groups of the SME boards. Assumed: check them against a real file.
_SME = {"NSE": {"SM", "ST", "SZ"}, "BSE": {"M", "MT", "MS"}}
_UPSTOX = ("isin", "trading_symbol", "name", "exchange_token", "instrument_type")
_NSE_LIST = ("symbol", "name of company", "series", "isin number")
_BSE_FILE = (
    "FinInstrmId",
    "TckrSymb",
    "SctySrs",
    "FinInstrmNm",
    "ISIN",
    "ElgbltyNrmlMkt",
    "DelFlg",
)

_Numbered = Iterable[tuple[int, ListedShare]]


def download_list(exchange: str, fetch: Fetch | None = None) -> ShareList:
    """Upstox's file of one exchange. Network errors are raised as they are; a file that can't
    be used raises ``FileFormatError``."""
    blob = (fetch or _fetch)(UPSTOX_URLS[exchange])
    _cap(len(blob), MAX_DOWNLOAD)
    for found in _upstox(_text(blob), datetime.now(IST).date()):
        if found.exchange == exchange:
            return found
    raise FileFormatError(f"The file holds no share of {exchange}.")


def read_list(blob: bytes, *, name: str, file_date: date) -> list[ShareList]:
    """A file saved by hand, one list for each exchange in it. ``name`` is the file's name."""
    text = _text(blob)
    if text.lstrip().startswith("["):
        return _upstox(text, file_date)
    header = [_column(c) for c in next(csv.reader(io.StringIO(text)), [])]
    if "name of company" in header and "isin number" in header:
        return [_nse_list(text, header, file_date)]
    if "fininstrmid" in header:
        # NSE's security file has the same layout, and it is no list of BSE's shares.
        if "BSE" not in name.upper():
            raise FileFormatError(
                f"{name} has the layout of an exchange's security file. Only BSE's is read, "
                "as BSE_EQ_SCRIP_<date>.csv. For NSE give EQUITY_L.csv or NSE.json.gz."
            )
        return [_bse_file(blob, file_date)]
    raise FileFormatError(f"{name} is not a list of shares that can be read.")


def merge(lists: Sequence[ShareList]) -> list[ShareList]:
    """Several files of one exchange become one list. A share in two of them appears once."""
    grouped: dict[str, list[ShareList]] = {}
    for item in lists:
        grouped.setdefault(item.exchange, []).append(item)
    out: list[ShareList] = []
    for exchange, files in grouped.items():
        if len(files) == 1:
            out += files
            continue
        shares, rejected = _usable(exchange, enumerate((s for f in files for s in f.shares), 1))
        out.append(
            ShareList(
                exchange,
                "+".join(dict.fromkeys(f.source for f in files)),
                min(f.file_date for f in files),
                shares,
                [*(r for f in files for r in f.rejected), *rejected],
            )
        )
    return out


def app_symbols(shares: Sequence[ListedShare]) -> list[tuple[str, ListedShare]]:
    """What the app calls each share: ``INFY`` on NSE, ``BSE:INFY`` on BSE. A BSE share whose
    ticker is missing, repeated or not allowed goes by its scrip code, or is left out."""
    used = Counter((s.exchange, s.ticker) for s in shares)
    out: list[tuple[str, ListedShare]] = []
    for share in shares:
        own = used[share.exchange, share.ticker] == 1 and _allowed(share.exchange, share.ticker)
        name = share.ticker if own else share.scrip_code
        if name is not None:
            out.append((InstrumentId.of(name, share.exchange).key, share))
    return out


def write_names(folder: Path, rows: Iterable[tuple[str, str, str, str]]) -> None:
    """``(exchange, symbol, name, isin)`` rows, in place of the file before in one step."""
    folder.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed below, before the rename
        "w", dir=folder, prefix=".names-", encoding="utf-8", newline="", delete=False
    )
    try:
        with handle:
            writer = csv.writer(handle)
            writer.writerow(("exchange", "symbol", "name", "isin"))
            writer.writerows(rows)
        os.chmod(handle.name, 0o644)  # a temporary file is for its owner only
        os.replace(handle.name, folder / NAMES_FILE)
    finally:
        Path(handle.name).unlink(missing_ok=True)


class ListNames:
    """Names and ISINs from the synced list, for ``StoredHistory`` to fill blanks with.

    Read again when the file changes.
    """

    def __init__(self, folder: Path | str, exchange: str = "NSE") -> None:
        self.path = Path(folder) / NAMES_FILE
        self._exchange = exchange
        self._read: tuple[tuple[int, int, int], dict[str, tuple[str, str]]] | None = None

    def details(self) -> dict[str, tuple[str, str]]:
        """``(name, isin)`` by symbol."""
        try:
            found = self.path.stat()
        except FileNotFoundError:
            return {}
        stamp = found.st_ino, found.st_mtime_ns, found.st_size
        if self._read is None or self._read[0] != stamp:
            with self.path.open(encoding="utf-8", newline="") as handle:
                self._read = (
                    stamp,
                    {
                        row["symbol"]: (row["name"], row["isin"])
                        for row in csv.DictReader(handle)
                        if row["exchange"] == self._exchange
                    },
                )
        return self._read[1]


def _fetch(url: str) -> bytes:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; trading-harness)", "Accept": "*/*"}
    blob = bytearray()
    with httpx.stream("GET", url, headers=headers, timeout=30, follow_redirects=True) as reply:
        reply.raise_for_status()
        for chunk in reply.iter_bytes():
            blob += chunk
            _cap(len(blob), MAX_DOWNLOAD)
    return bytes(blob)


def _cap(size: int, limit: int) -> None:
    if size > limit:
        raise FileFormatError(f"The file is too large: more than {limit} bytes.")


def _text(blob: bytes) -> str:
    """``file_text``, which refuses a web page, after a look at how large it will unpack."""
    try:
        if blob[:2] == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=io.BytesIO(blob)) as packed:
                blob = packed.read(MAX_UNPACKED + 1)
        elif blob[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(blob)) as archive:
                _cap(sum(entry.file_size for entry in archive.infolist()), MAX_UNPACKED)
    except (OSError, EOFError, zlib.error, zipfile.BadZipFile) as error:
        raise FileFormatError(f"The file is damaged: {error}") from None
    _cap(len(blob), MAX_UNPACKED)
    return file_text(blob)


def _upstox(text: str, file_date: date) -> list[ShareList]:
    try:
        entries = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise FileFormatError(f"The file is damaged: {error}") from None
    found: dict[str, list[tuple[int, dict[str, object]]]] = {}
    for number, entry in enumerate(entries if isinstance(entries, list) else [], 1):
        if isinstance(entry, dict) and entry.get("segment") in ("NSE_EQ", "BSE_EQ"):
            found.setdefault(entry["segment"][:3], []).append((number, entry))
    if not found:
        raise FileFormatError("The file holds no share: no entry of NSE_EQ or BSE_EQ.")
    lists = []
    for exchange, rows in found.items():
        if missing := [f for f in _UPSTOX if not any(f in entry for _, entry in rows)]:
            raise FileFormatError(f"The {exchange} file lacks the field {missing[0]}.")
        shares = (
            (
                number,
                _share(
                    exchange,
                    ticker=_word(entry, "trading_symbol"),
                    # For BSE the exchange token is taken to be the scrip code. Assumed: check it
                    # against a real file.
                    code=_word(entry, "exchange_token"),
                    isin=_word(entry, "isin"),
                    name=_word(entry, "name"),
                    series=_word(entry, "instrument_type"),
                ),
            )
            for number, entry in rows
        )
        lists.append(_listed(exchange, "upstox", file_date, shares))
    return lists


def _nse_list(text: str, header: list[str], file_date: date) -> ShareList:
    if missing := [c for c in _NSE_LIST if c not in header]:
        raise FileFormatError(f"The NSE list lacks the column {missing[0]}.")
    where = [header.index(c) for c in _NSE_LIST]
    lines = csv.reader(io.StringIO(text))
    next(lines)
    shares = []
    for number, cells in enumerate(lines, 2):
        if not any(cells):
            continue
        if len(cells) <= max(where):
            raise FileFormatError(f"The NSE list is cut short at line {number}.")
        ticker, name, series, isin = (cells[at].strip() for at in where)
        share = _share("NSE", ticker=ticker, code="", isin=isin, name=name, series=series)
        shares.append((number, share))
    return _listed("NSE", "nse_equity_list", file_date, shares)


def _bse_file(blob: bytes, file_date: date) -> ShareList:
    found: dict[str, tuple[int, dict[str, str]]] = {}
    for number, row in _table(blob, _BSE_FILE, "BSE security file"):
        if row["DelFlg"] == "Y":
            continue
        # A stock can be listed in a group it has left, switched off there.
        code = row["FinInstrmId"]
        if code not in found or row["ElgbltyNrmlMkt"] == "1":
            found[code] = number, row
    shares = (
        (
            number,
            _share(
                "BSE",
                ticker=row["TckrSymb"],
                code=code,
                isin=row["ISIN"],
                name=row["FinInstrmNm"],
                series=row["SctySrs"],
            ),
        )
        for code, (number, row) in found.items()
    )
    return _listed("BSE", "bse_scrip_file", file_date, shares)


def _word(entry: dict[str, object], name: str) -> str:
    value = entry.get(name)
    return "" if value is None else str(value).strip()


def _share(
    exchange: str, *, ticker: str, code: str, isin: str, name: str, series: str
) -> ListedShare:
    ticker, series = ticker.upper(), series.upper()[:8]
    scrip = code if exchange == "BSE" and code.isdigit() and len(code) <= 10 else None
    board: Board = "sme" if series in _SME[exchange] else "main"
    # A BSE ticker too long to be one is left out: the share goes by its scrip code.
    if exchange == "BSE" and len(ticker) > 32:
        ticker = ""
    return ListedShare(exchange, ticker, scrip, isin.upper(), name[:200], series, board)


def _listed(exchange: str, source: str, file_date: date, rows: _Numbered) -> ShareList:
    shares, rejected = _usable(exchange, rows)
    if not shares:
        # An empty list, applied, would delist every stock.
        raise FileFormatError(f"The {exchange} file holds no share that could be read.")
    return ShareList(exchange, source, file_date, shares, rejected)


def _usable(exchange: str, rows: _Numbered) -> tuple[list[ListedShare], list[RejectedRow]]:
    """The shares among ``rows``, and those that can't be used, each with why."""
    rejected: list[RejectedRow] = []

    def reject(number: int, share: ListedShare, reason: str) -> None:
        rejected.append(RejectedRow(number, share.ticker[:32], reason))

    by_isin: dict[str, list[tuple[int, ListedShare]]] = {}
    for number, share in rows:
        if share.ticker.endswith(("NSETEST", "BSETEST")):
            continue
        if not ISIN.fullmatch(share.isin):
            reject(number, share, "no valid ISIN")
        elif not (share.isin.startswith(("INE", "IN9")) and share.isin[7:9] == "01"):
            continue  # a fund, a bond or a unit: no share
        elif exchange == "NSE" and not _allowed(exchange, share.ticker):
            reject(number, share, "no ticker, or one that the app can't use")
        else:
            by_isin.setdefault(share.isin, []).append((number, share))

    good: list[tuple[int, ListedShare]] = []
    for copies in by_isin.values():
        if len({(s.ticker, s.scrip_code) for _, s in copies}) == 1:
            good.append(copies[0])
        else:
            for number, share in copies:
                reject(number, share, "two shares with the same ISIN")

    if exchange == "NSE":
        used = Counter(s.ticker for _, s in good)
        for number, share in good:
            if used[share.ticker] > 1:
                reject(number, share, "two shares with the same ticker")
        good = [(n, s) for n, s in good if used[s.ticker] == 1]
    return [share for _, share in good], rejected


def _allowed(exchange: str, ticker: str) -> bool:
    try:
        InstrumentId(f"{exchange}:{ticker}")
    except ValueError:
        return False
    return True


def _column(name: str) -> str:
    return " ".join(name.replace("_", " ").split()).casefold()
