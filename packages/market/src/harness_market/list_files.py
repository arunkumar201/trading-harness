"""The exchanges' list files, turned into instrument master records.

NSE and BSE publish a daily security file in one shared layout (``NSE_CM_security_*.csv.gz``
and ``BSE_EQ_SCRIP_*.csv``): symbol, series, ISIN, lot, tick size in paise and whether the
stock is in the closing auction. NSE's circuit bands are in a second file, ``sec_list.csv``.
Neither gives a sector: that comes from a list of ``Symbol`` and ``Industry``. Splits and bonuses
come from the corporate actions list that NSE's website offers as CSV.

Nothing is downloaded. The NSE columns come from other people's code and test files, not from a
file we fetched, and BSE's header has not been seen at all, so try a real file of each first. A
file without an expected column is refused and the column is named.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation

from harness_market.ids import InstrumentId
from harness_market.providers.exchange_files import ISIN, FileFormatError, RejectedRow, file_text
from harness_market.providers.nse_actions import ActionList, read_actions
from harness_market.reference import InstrumentMaster, InstrumentVersion

NSE_SERIES = ("EQ", "BE", "BZ")
"""The main board's shares and ETFs, including those moved to trade-for-trade."""

_SECURITY = (
    "FinInstrmId",
    "TckrSymb",
    "SctySrs",
    "FinInstrmNm",
    "ISIN",
    "NewBrdLotQty",
    "BidIntrvl",
    "ElgbltyNrmlMkt",
    "ElgbltyClsgAuctnSsn",
    "DelFlg",
)
_BANDS = ("Symbol", "Series", "Band")
Row = dict[str, str]


@dataclass(frozen=True)
class Listing:
    """What one day's list files say."""

    exchange: str
    day: date
    rows: list[InstrumentVersion]
    rejected: list[RejectedRow]
    unread: frozenset[str]
    """Symbols and ISINs of the rejected rows."""
    has_bands: bool

    def apply_to(self, master: InstrumentMaster) -> InstrumentMaster:
        """``InstrumentMaster.apply_listing``, keeping what these files can't say.

        A stock keeps its sector (and, without a band file, its band), and a stock whose row was
        rejected stays as it was, so it isn't taken for delisted.
        """
        live = [v for v in master.versions if v.exchange == self.exchange and v.valid_to is None]
        by_isin = {v.isin: v for v in live}
        by_symbol = {v.symbol: v for v in live}
        taken = {v.instrument_uid for v in live}
        isins = {v.isin for v in self.rows}
        rows = []
        for row in self.rows:
            old = by_isin.get(row.isin)
            if old is None:
                named = by_symbol.get(row.symbol)
                old = named if named is not None and named.isin not in isins else None
            if old is not None:
                band = row.circuit_band_pct if self.has_bands else old.circuit_band_pct
                row = replace(row, sector=old.sector, circuit_band_pct=band)
            elif row.instrument_uid in taken:
                # Another stock was first seen with this ISIN and has a new one now.
                row = replace(row, instrument_uid=f"{row.instrument_uid}:{self.day}")
            rows.append(row)
        symbols = {v.symbol for v in rows}
        rows += [
            v
            for v in live
            if (v.symbol in self.unread or v.isin in self.unread)
            and v.symbol not in symbols
            and v.isin not in isins
        ]
        return master.apply_listing(self.exchange, rows, self.day)


def nse_listing(
    securities: bytes, bands: bytes, day: date, *, series: Collection[str] = NSE_SERIES
) -> Listing:
    """``securities`` is the security file and ``bands`` is ``sec_list.csv``, both as
    downloaded. ``day`` is the first trading day they describe."""
    table = {
        (row["Symbol"], row["Series"]): row["Band"]
        for _, row in _table(bands, _BANDS, "NSE band file")
    }

    def band(row: Row) -> Decimal | None:
        text = table.get((row["TckrSymb"], row["SctySrs"]))
        if text is None:
            raise ValueError("no price band in the band file")
        if text.casefold() == "no band":
            return None
        return _positive(text, "price band")

    return _listing(
        "NSE",
        day,
        securities,
        symbol="TckrSymb",
        # ``$`` marks BSE-only stocks that NSE's file also carries.
        wanted=lambda row: row["SctySrs"] in series and not row["TckrSymb"].endswith("$"),
        band=band,
        has_bands=True,
    )


def bse_listing(securities: bytes, day: date) -> Listing:
    """BSE's security file, shares only. Stocks are named by scrip code, as in
    ``BseDailySource``. The file has no circuit bands: a stock keeps the band it had, and a new
    one has none."""
    return _listing(
        "BSE",
        day,
        securities,
        symbol="FinInstrmId",
        # Characters 8 and 9 of an Indian ISIN say what was issued: 01 is a share.
        wanted=lambda row: row["ISIN"].startswith("INE") and row["ISIN"][7:9] == "01",
        band=lambda _: None,
        has_bands=False,
    )


def sectors(blob: bytes) -> dict[str, str]:
    """Each symbol's sector, from any CSV with the columns ``Symbol`` and ``Industry``."""
    rows = _table(blob, ("Symbol", "Industry"), "sector file")
    return {row["Symbol"].upper(): row["Industry"] for _, row in rows if row["Industry"]}


def nse_share_actions(blob: bytes) -> ActionList:
    """The splits and bonuses in NSE's corporate actions list, saved from its website as CSV."""
    columns = {"SYMBOL": "symbol", "SERIES": "series", "PURPOSE": "subject", "EX-DATE": "exDate"}
    rows = _table(blob, tuple(columns), "NSE corporate actions file")
    # The website sends the same rows as JSON, so one reader knows the words of both.
    named = [{columns[name]: cell for name, cell in row.items()} for _, row in rows]
    return read_actions(json.dumps(named).encode())


def _listing(
    exchange: str,
    day: date,
    blob: bytes,
    *,
    symbol: str,
    wanted: Callable[[Row], bool],
    band: Callable[[Row], Decimal | None],
    has_bands: bool,
) -> Listing:
    found: dict[str, list[tuple[int, Row]]] = {}
    for number, row in _table(blob, _SECURITY, f"{exchange} security file"):
        if row["DelFlg"] == "Y" or row["TckrSymb"].endswith("NSETEST") or not wanted(row):
            continue
        found.setdefault(row[symbol].upper(), []).append((number, row))

    rows: list[tuple[int, InstrumentVersion]] = []
    rejected: list[RejectedRow] = []
    unread: set[str] = set()

    def reject(number: int, name: str, isin: str, reason: str) -> None:
        rejected.append(RejectedRow(number, name, reason))
        unread.update((name, isin))

    for name, lines in found.items():
        # A stock can be listed in a series it has left, switched off there.
        lines = [line for line in lines if line[1]["ElgbltyNrmlMkt"] == "1"] or lines
        if len(lines) > 1:
            for number, row in lines:
                reject(number, name, row["ISIN"], "listed twice")
            continue
        number, row = lines[0]
        try:
            rows.append((number, _version(exchange, name, day, row, band(row))))
        except ValueError as error:
            reject(number, name, row["ISIN"], str(error))

    seen: dict[str, int] = {}
    for _, version in rows:
        seen[version.isin] = seen.get(version.isin, 0) + 1
    for number, version in rows:
        if seen[version.isin] > 1:
            reject(number, version.symbol, version.isin, "two stocks with the same ISIN")
    good = [version for _, version in rows if seen[version.isin] == 1]
    if not good:
        # Applying an empty list would delist every stock.
        raise FileFormatError(f"The {exchange} files hold no stock that could be read.")
    return Listing(exchange, day, good, rejected, frozenset(unread), has_bands)


def _version(
    exchange: str, symbol: str, day: date, row: Row, band: Decimal | None
) -> InstrumentVersion:
    InstrumentId.of(symbol, exchange)  # refuses a symbol the rest of the service can't use
    if not ISIN.fullmatch(row["ISIN"]):
        raise ValueError("no valid ISIN")
    lot = _positive(row["NewBrdLotQty"], "lot size")
    if lot != int(lot):
        raise ValueError("lot size is not a whole number")
    return InstrumentVersion(
        instrument_uid=f"{exchange}:{row['ISIN']}",
        exchange=exchange,
        symbol=symbol,
        isin=row["ISIN"],
        name=row["FinInstrmNm"],
        series=row["SctySrs"],
        sector=None,
        tick_size=_positive(row["BidIntrvl"], "tick size").scaleb(-2),
        lot_size=int(lot),
        circuit_band_pct=band,
        valid_from=day,
        valid_to=None,
        source=f"{exchange.lower()}_security_file",
        closing_auction=row["ElgbltyClsgAuctnSsn"] == "1",
    )


def _positive(text: str, what: str) -> Decimal:
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"{what} is not a number") from None
    if not number.is_finite() or number <= 0:
        raise ValueError(f"{what} is not positive")
    return number


def _table(blob: bytes, columns: Sequence[str], what: str) -> Iterator[tuple[int, Row]]:
    lines = csv.reader(io.StringIO(file_text(blob)))
    header = [name.strip().casefold() for name in next(lines, [])]
    if missing := [c for c in columns if c.casefold() not in header]:
        raise FileFormatError(f"The {what} lacks the column {missing[0]}.")
    where = {c: header.index(c.casefold()) for c in columns}
    for number, cells in enumerate(lines, 2):
        if not any(cells):
            continue
        if len(cells) <= max(where.values()):
            raise FileFormatError(f"The {what} is cut short at line {number}.")
        yield number, {c: cells[at].strip() for c, at in where.items()}
