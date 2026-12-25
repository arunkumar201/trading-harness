"""Takes in the list of NSE and BSE shares by hand.

    python -m harness_api.listings sync                     # Upstox's files, downloaded now
    python -m harness_api.listings sync --file EQUITY_L.csv SME_EQUITY_L.csv
    python -m harness_api.listings sync --dry-run           # only says what would change

``--file`` takes files saved in a browser: Upstox's ``NSE.json.gz`` and ``BSE.json.gz``, NSE's
``EQUITY_L.csv`` and ``SME_EQUITY_L.csv``, and BSE's ``BSE_EQ_SCRIP_<date>.csv``. Give both of
NSE's lists together. Running this is the owner's choice to use the files: the switch of the
integration ``stock_list`` only decides about the daily job.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import httpx
from harness.calendar import IST
from harness_market.listings import ShareList, merge, read_list
from harness_market.providers.exchange_files import FileFormatError

from harness_api.db import create_engine, create_sessions, migrate
from harness_api.listings.sync import Report, from_upstox, take, write_list_names
from harness_api.settings import Settings

_SHOWN = 50


async def sync(settings: Settings, files: Sequence[Path], dry_run: bool) -> int:
    """0 if every list was taken in."""
    try:
        lists = merge([found for path in files for found in _read(path)])
    except (OSError, FileFormatError) as error:
        print(f"Nothing was changed. {error}", file=sys.stderr)
        return 1
    engine = create_engine(settings.database_url.get_secret_value())
    failed = 0
    try:
        if settings.auto_migrate:
            await migrate(engine)
        sessions = create_sessions(engine)
        reports: list[Report] = []
        for found in lists:
            reports.append(await take(sessions, found, dry_run=dry_run))
        for exchange in () if files else ("NSE", "BSE"):
            try:
                reports.append(await from_upstox(sessions, exchange, dry_run=dry_run))
            except httpx.HTTPError as error:
                failed += 1
                print(
                    f"{exchange}: not downloaded ({type(error).__name__}). Save the file in a "
                    "browser and give it with --file.",
                    file=sys.stderr,
                )
        for report in reports:
            _print(report)
            failed += report.refused is not None
        if not dry_run and any(report.refused is None for report in reports):
            await write_list_names(sessions, settings.market_data_dir)
    finally:
        await engine.dispose()
    if dry_run:
        print("A dry run: nothing was changed.")
    return 1 if failed else 0


def _read(path: Path) -> list[ShareList]:
    day = datetime.fromtimestamp(path.stat().st_mtime, IST).date()
    return read_list(path.read_bytes(), name=path.name, file_date=day)


def _print(report: Report) -> None:
    if report.refused:
        print(f"{report.exchange}: refused. {report.refused}")
        return
    said = ", ".join(f"{name} {count}" for name, count in report.counts.items())
    print(f"{report.exchange}: {said}")
    for title, lines in (("Changes", report.changes), ("For review", report.review)):
        if lines:
            print(f"  {title}:")
            print("".join(f"    {line}\n" for line in lines[:_SHOWN]), end="")
        if len(lines) > _SHOWN:
            print(f"    and {len(lines) - _SHOWN} more")


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness_api.listings")
    command = parser.add_subparsers(dest="command", required=True).add_parser(
        "sync", help="take in the list of NSE and BSE shares"
    )
    command.add_argument("--file", type=Path, nargs="+", action="extend", default=[])
    command.add_argument("--dry-run", action="store_true", help="only say what would change")
    chosen = parser.parse_args(arguments)
    return asyncio.run(sync(Settings(), chosen.file, chosen.dry_run))


if __name__ == "__main__":
    sys.exit(main())
