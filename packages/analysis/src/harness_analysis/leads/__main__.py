"""Test the lead rules on past prices: ``python -m harness_analysis.leads --data bhavcopy``.

Without ``--data`` it runs on made-up prices, which proves nothing about the rules.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from harness.market import SyntheticProvider
from harness.tools import ToolError
from harness_market import BarStore, NamesFile, ShareActionFile, StoredHistory
from harness_market.announcements import Announcement, AnnouncementStore

from harness_analysis.leads import rules, shares
from harness_analysis.leads.evaluate import evaluate, report_text


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="harness_analysis.leads", description=__doc__)
    parser.add_argument("--data", choices=("synthetic", "bhavcopy"), default="synthetic")
    parser.add_argument("--start", type=date.fromisoformat, help="first session to test")
    parser.add_argument("--end", type=date.fromisoformat, help="last session to test")
    parser.add_argument(
        "--folder",
        type=Path,
        default=os.environ.get("MARKET_DATA_DIR") or "data/market",
        help="where the app keeps the NSE prices",
    )
    args = parser.parse_args(argv)
    provider = (
        StoredHistory(
            BarStore(args.folder, synthetic=False),
            actions=ShareActionFile(args.folder),
            instruments=NamesFile(args.folder),
        )
        if args.data == "bhavcopy"
        else SyntheticProvider()
    )
    try:
        panel = provider.panel(shares(provider, gone=True))
        meta = provider.meta()
        found = AnnouncementStore().newest(limit=sys.maxsize - 1)
        news: list[Announcement] = []
        if found.synthetic == provider.synthetic:  # never made-up news beside real prices
            news = found.items
            meta.issues += found.issues
        else:
            meta.issues.append("No announcements were used: none are loaded for these stocks.")
        report = evaluate(rules.pick, panel, meta, news, start=args.start, end=args.end)
    except (ToolError, ValueError) as error:
        raise SystemExit(str(error)) from error
    print(report_text(report))


if __name__ == "__main__":
    main()
