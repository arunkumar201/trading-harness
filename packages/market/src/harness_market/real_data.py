"""Makes NSE files that you saved ready for the app, and checks them. Downloads nothing.

python -m harness_market.real_data prices BhavCopy_NSE_CM_*.zip
python -m harness_market.real_data names --securities NSE_CM_security_*.csv.gz --bands sec_list.csv
python -m harness_market.real_data actions CF-CA-equities-*.csv
python -m harness_market.real_data check

It writes to the folder in OPENQUANT_DATA_DIR. docs/real-data.md has the steps.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from harness.market import BhavcopyProvider, ShareAction, instruments_csv
from harness.nse_sync import load_session, save_actions
from harness.tools import ToolError
from oq_data.config import get_paths

from harness_market.list_files import Listing, nse_listing, nse_share_actions, sectors
from harness_market.price_check import check_prices
from harness_market.providers.exchange_files import nse_file_day
from harness_market.reference import InstrumentMaster
from harness_market.session import IST


def _prices(files: list[Path]) -> int:
    for file in files:
        try:
            _one_day(file.read_bytes())
        except (ValueError, KeyError) as error:
            raise SystemExit(f"{file}: {error}") from None
    return 0


def _one_day(blob: bytes) -> None:
    day = nse_file_day(blob)
    print(f"{day}: {load_session(day, fetch=lambda _: blob)} rows")


def _names(securities: Path, bands: Path, day: date, sector_file: Path | None) -> int:
    file = instruments_csv(get_paths())
    master = InstrumentMaster.from_csv(file) if file.exists() else InstrumentMaster([])
    listing: Listing = nse_listing(securities.read_bytes(), bands.read_bytes(), day)
    master = listing.apply_to(master)
    if sector_file is not None:
        known = sectors(sector_file.read_bytes())
        # Not a change in the stock, so its record goes on.
        master = InstrumentMaster(
            replace(v, sector=known[v.symbol])
            if v.exchange == "NSE" and v.valid_to is None and v.symbol in known
            else v
            for v in master.versions
        )
    file.parent.mkdir(parents=True, exist_ok=True)
    part = file.with_suffix(".part")
    master.to_csv(part)
    part.replace(file)
    live = master.details("NSE", day).values()
    print(f"{len(live)} stocks with a name, {sum(bool(i.sector) for i in live)} with a sector.")
    _list("Rows that could not be read", (f"{r.symbol}: {r.reason}" for r in listing.rejected))
    print(f"Written to {file}")
    return 0


def _actions(files: list[Path], start_again: bool) -> int:
    found: list[tuple[ShareAction, str]] = []
    unread: list[str] = []
    for file in files:
        read = nse_share_actions(file.read_bytes())
        found += read.actions
        unread += read.unread
    if not found and not unread:
        raise SystemExit("There is no split or bonus in these files, so nothing was changed.")
    if found:
        stored = save_actions(found, replace=start_again)
        print(f"Splits and bonuses read: {len(found)}. Stored now: {stored}.")
    _list("Not read, so add these by hand", unread)
    return 1 if unread else 0


def _check() -> int:
    found = check_prices(BhavcopyProvider())
    print(f"NSE prices from {found.first} to {found.last}.")
    _list("Days with no price file", map(str, found.missing_days))
    _list("Years without a holiday list, not checked", map(str, found.unchecked_years))
    _list(
        "Gaps in a stock's prices",
        (f"{g.symbol} from {g.first} to {g.last}, sessions: {g.sessions}" for g in found.gaps),
    )
    _list(
        "Jumps that no loaded split or bonus explains",
        (f"{j.symbol} on {j.day}: {j.move_pct:+.1f}% since {j.since}" for j in found.jumps),
    )
    _list("No name", found.unnamed)
    _list("No sector", found.without_sector)
    _list("No price on the last day", found.stopped)
    print("No problem found." if not found.problems else f"Problems found: {found.problems}.")
    return 1 if found.problems else 0


def _list(title: str, lines: Iterable[str]) -> None:
    if rows := list(lines):
        print(f"\n{title} ({len(rows)}):", *rows, sep="\n  ")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m harness_market.real_data",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    prices = commands.add_parser("prices", help="load NSE's daily price files that you saved")
    prices.add_argument("files", type=Path, nargs="+")
    names = commands.add_parser("names", help="load names, and sectors if you have them")
    names.add_argument("--securities", type=Path, required=True, help="NSE_CM_security_*.csv.gz")
    names.add_argument("--bands", type=Path, required=True, help="sec_list.csv")
    names.add_argument("--sectors", type=Path, help="a CSV with the columns Symbol and Industry")
    names.add_argument(
        "--day",
        type=date.fromisoformat,
        default=datetime.now(IST).date(),
        help="the day of the files, as 2026-12-24. Today if left out",
    )
    actions = commands.add_parser("actions", help="load splits and bonuses")
    actions.add_argument("files", type=Path, nargs="+", help="NSE's corporate actions as CSV")
    actions.add_argument(
        "--replace", action="store_true", help="forget the ones loaded before, if one was wrong"
    )
    commands.add_parser("check", help="name gaps, unexplained jumps and missing names")
    args = parser.parse_args(argv)
    try:
        if args.command == "prices":
            return _prices(args.files)
        if args.command == "names":
            return _names(args.securities, args.bands, args.day, args.sectors)
        if args.command == "actions":
            return _actions(args.files, args.replace)
        return _check()
    except (OSError, ValueError, ToolError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    sys.exit(main())
