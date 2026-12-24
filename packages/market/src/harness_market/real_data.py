"""Puts NSE's names beside the collected prices, and checks them. Downloads nothing.

python -m harness_market.real_data names --securities NSE_CM_security_*.csv.gz --bands sec_list.csv
python -m harness_market.real_data check

It reads and writes the app's price folder, MARKET_DATA_DIR. docs/real-data.md has the steps.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from harness.tools import ToolError

from harness_market.history import StoredHistory
from harness_market.list_files import nse_listing, sectors
from harness_market.price_check import check_prices
from harness_market.reference import InstrumentMaster, NamesFile
from harness_market.session import IST
from harness_market.share_actions import ShareActionFile
from harness_market.store import BarStore


def _names(folder: Path, securities: Path, bands: Path, day: date, sector_file: Path | None) -> int:
    file = NamesFile(folder).path
    master = InstrumentMaster.from_csv(file) if file.exists() else InstrumentMaster([])
    listing = nse_listing(securities.read_bytes(), bands.read_bytes(), day)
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


def _check(folder: Path) -> int:
    found = check_prices(
        StoredHistory(
            BarStore(folder, synthetic=False),
            actions=ShareActionFile(folder),
            instruments=NamesFile(folder),
        )
    )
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
    parser.add_argument(
        "--folder",
        type=Path,
        default=os.environ.get("MARKET_DATA_DIR") or "data/market",
        help="where the app keeps the NSE prices",
    )
    commands = parser.add_subparsers(dest="command", required=True)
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
    commands.add_parser("check", help="name gaps, unexplained jumps and missing names")
    args = parser.parse_args(argv)
    try:
        if args.command == "names":
            return _names(args.folder, args.securities, args.bands, args.day, args.sectors)
        return _check(args.folder)
    except (OSError, ValueError, ToolError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    sys.exit(main())
