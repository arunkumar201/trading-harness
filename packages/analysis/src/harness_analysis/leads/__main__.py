"""Test the lead rules on past prices: ``python -m harness_analysis.leads --data bhavcopy``.

Without ``--data`` it runs on made-up prices, which proves nothing about the rules.

``--gate`` judges the rules from 2025 on and adds the answer to docs/models/leads.md. Exit codes:
0 pass, 1 fail, 2 not enough data, 3 no answer (refused or broken).
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from collections.abc import Sequence
from datetime import date
from functools import partial
from pathlib import Path
from typing import NoReturn

import pandas as pd
from harness.market import MarketDataProvider, SyntheticProvider
from harness.tools import ToolError
from harness_market import BarStore, NamesFile, ShareActionFile, StoredHistory
from harness_market.announcements import Announcement, AnnouncementStore

from harness_analysis.leads import gate, rules, shares
from harness_analysis.leads.evaluate import evaluate, report_text

EXIT_CODES: dict[gate.Answer, int] = {"pass": 0, "fail": 1, "not enough data": 2}
NO_ANSWER = 3


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse would exit with 2, which the gate means as "not enough data".
        self.print_usage(sys.stderr)
        self.exit(NO_ANSWER, f"{self.prog}: error: {message}\n")


def _percent(text: str) -> float:
    value = float(text)
    if not 0 <= value <= 10:  # "nan" is refused here too
        raise argparse.ArgumentTypeError("a percentage from 0 to 10")
    return value / 100


def main(argv: Sequence[str] | None = None) -> int:
    parser = _Parser(
        prog="harness_analysis.leads",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--data", choices=("synthetic", "bhavcopy"), default="synthetic")
    parser.add_argument("--start", type=date.fromisoformat, help="first session to test")
    parser.add_argument("--end", type=date.fromisoformat, help="last session to test")
    parser.add_argument("--rule", choices=rules.RULES, help="test one rule alone")
    parser.add_argument(
        "--slippage",
        type=_percent,
        default=gate.SLIPPAGE,
        metavar="PERCENT",
        help="of the price, lost on each side (default 0.10)",
    )
    parser.add_argument("--gate", action="store_true", help="pass or fail, on days from 2025 on")
    parser.add_argument(
        "--folder",
        type=Path,
        default=os.environ.get("MARKET_DATA_DIR") or "data/market",
        help="where the app keeps the NSE prices",
    )
    args = parser.parse_args(argv)
    try:
        return _run(args)
    except Exception as error:
        expected = isinstance(error, ToolError | ValueError)
        if not args.gate:
            if expected:
                raise SystemExit(str(error)) from error
            raise
        # Python would exit with 1, which a script would read as "fail".
        if not expected:
            traceback.print_exc()
        print(f"No answer from the gate: {error}", file=sys.stderr)
        return NO_ANSWER


def _run(args: argparse.Namespace) -> int:
    names = NamesFile(args.folder)
    provider: MarketDataProvider = SyntheticProvider()
    funds: set[str] = set()
    if args.data == "bhavcopy":
        provider = StoredHistory(
            BarStore(args.folder, synthetic=False),
            actions=ShareActionFile(args.folder),
            instruments=names,
        )
        # Also those that did not trade on the last day, which ``shares`` can't tell apart.
        funds = {s for s, i in names.details().items() if (i.isin or "").startswith("INF")}
    if args.gate:
        _ready_for_the_gate(args, names)
    panel = provider.panel([s for s in shares(provider, gone=True) if s not in funds])
    if args.gate:
        _splits_are_loaded(args.folder, panel["close"].index[-1].date())
    meta = provider.meta()
    found = AnnouncementStore().newest(limit=sys.maxsize - 1)
    news: list[Announcement] = []
    if found.synthetic == provider.synthetic:  # never made-up news beside real prices
        news = found.items
        meta.issues += found.issues
    else:
        meta.issues.append("No announcements were used: none are loaded for these stocks.")
    rule = partial(rules.pick, only=(args.rule,)) if args.rule else rules.pick
    if not args.gate:
        report = evaluate(
            rule, panel, meta, news, start=args.start, end=args.end, slippage=args.slippage
        )
        print(f"Rule: {args.rule or 'all'}")
        print(report_text(report))
        return 0
    result = gate.run_gate(rule, panel, meta, news, slippage=args.slippage)
    # Written before anything is told, so that no run can be seen and then left out.
    gate.write_down(
        result,
        rule=args.rule or "all",
        news_from=min((a.date for a in news), default=None),
    )
    print(f"Rule: {args.rule or 'all'}")
    print(report_text(result.report))
    print(f"\nThe gate, on days from {gate.GATE_FROM}:")
    for judged in result.horizons:
        over = "none" if judged.difference is None else f"{judged.difference:+.2%}"
        lower = "not worked out" if judged.lower is None else f"{judged.lower:+.2%}"
        print(
            f"  After {judged.horizon} sessions: {judged.leads} finished, {over} over the average "
            f"stock, lower end of the 90% range {lower}"
        )
    print(f"Result: {result.answer} (written to {gate.LOG})")
    return EXIT_CODES[result.answer]


def _ready_for_the_gate(args: argparse.Namespace, names: NamesFile) -> None:
    if args.data != "bhavcopy":
        raise ValueError("The gate does not judge sample data: add --data bhavcopy.")
    if args.start or args.end:
        raise ValueError("The gate chooses its own days: leave out --start and --end.")
    if not names.details():
        raise ValueError(
            f"There are no names in {names.path}, so funds would count as stocks. "
            "docs/real-data.md says how to add them."
        )
    if not gate.LOG.is_file():
        raise ValueError(f"{gate.LOG} is not there. Run the gate from a clone of the repo.")


def _splits_are_loaded(folder: Path, last: date) -> None:
    """A split that is not loaded looks like a fall. It lowers the average, which favours a pass."""
    actions = ShareActionFile(folder)
    # The evening job only fetches the days near today, so a file alone says little about 2025.
    found = {f"{a.ex_date:%Y-%m}" for a in actions.between(gate.GATE_FROM, date.max)}
    months = map(str, pd.period_range(gate.GATE_FROM, last, freq="M"))
    if missing := [month for month in months if month not in found]:
        raise ValueError(
            f"There are no splits or bonuses in {actions.path} for {', '.join(missing)}. "
            "docs/real-data.md says how to add them."
        )


if __name__ == "__main__":
    raise SystemExit(main())
