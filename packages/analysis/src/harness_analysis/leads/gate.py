"""The pass/fail gate of the lead rules, fixed before any run on real prices.

The rules are tuned on days before 2025. The gate judges only the days from 2025 on. It needs
prices that start in the first week of 2025 or earlier, and 250 judged sessions, and passes when
after 5 and after 20 sessions alike

* 100 or more leads have finished,
* the leads gained more than the average stock over the rules' floor of traded value, and
* the lower end of a 90% range of that gain is above zero too.

Don't change these to suit a result. Each run on real prices is a row in ``docs/models/leads.md``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from importlib.resources import files
from pathlib import Path
from typing import Literal

import numpy as np
from harness.calendar import IST
from harness.market import DataMeta, Panel
from harness_market.announcements import Announcement

from harness_analysis.leads.evaluate import Report, evaluate
from harness_analysis.leads.rules import MIN_TRADED_VALUE, WINDOW
from harness_analysis.leads.types import PickLeads

GATE_FROM = date(2025, 1, 1)
NEEDED = 100
START_BY = date(2025, 1, 7)
SESSIONS = 250
"""Judged ones, about a year. The range of a short window is far too narrow."""
SLIPPAGE = 0.001
"""0.10% a side. A run may take more, never less."""
BLOCK = 20
"""Sessions. Leads this close together share holding days, so they are drawn together."""
_RESAMPLES = 10_000
_SEED = 20250101
LOG = Path(__file__).parents[5] / "docs" / "models" / "leads.md"
"""In a clone of the repo. An installed copy has none, and the gate does not run without it."""

Answer = Literal["pass", "fail", "not enough data"]


@dataclass(frozen=True, slots=True)
class Judged:
    horizon: int
    leads: int
    """Finished ones."""
    difference: float | None
    """Mean of each lead less the average stock."""
    lower: float | None
    """The lower end of its 90% range. None when there is too little to judge."""


@dataclass(frozen=True, slots=True)
class GateResult:
    report: Report
    horizons: tuple[Judged, ...]
    answer: Answer
    code_version: str


def lower_end(sessions: Sequence[Sequence[float]]) -> float:
    """The lower end of the 90% range of the mean lead, from whole blocks of 20 sessions.

    ``sessions`` holds, for each session in order, what each of its leads made over the average
    stock. A block starts at any session and runs on from the last to the first, so every session
    is drawn as often as any other (a circular block bootstrap). The seed is fixed.
    """
    count = len(sessions)

    def blocks(of_session: list[float]) -> np.ndarray:
        return np.convolve(np.resize(of_session, count + BLOCK - 1), np.ones(BLOCK), "valid")

    gains, leads = blocks([sum(s) for s in sessions]), blocks([len(s) for s in sessions])
    starts = np.random.default_rng(_SEED).integers(count, size=(_RESAMPLES, -(-count // BLOCK)))
    gain, drawn = gains[starts].sum(axis=1), leads[starts].sum(axis=1)
    # A draw without a lead gained nothing.
    means = np.divide(gain, drawn, out=np.zeros_like(gain), where=drawn > 0)
    return float(np.quantile(means, 0.05))


def run_gate(
    rule: PickLeads,
    panel: Panel,
    meta: DataMeta,
    announcements: Sequence[Announcement] = (),
    *,
    slippage: float = SLIPPAGE,
) -> GateResult:
    """Ask ``rule`` for the leads of every session from 2025 on, and judge them."""
    if meta.synthetic:
        raise ValueError("The gate does not judge sample data: its prices are made up.")
    if not slippage >= SLIPPAGE:
        raise ValueError(f"The gate takes a slippage of at least {SLIPPAGE:.2%} a side.")
    code = _code_version()  # before the run, so an edit made during it doesn't count
    days = panel["close"].index
    # The floor of traded value is measured over the 20 sessions before a day.
    start = max(GATE_FROM, days[WINDOW].date()) if len(days) > WINDOW else GATE_FROM
    report = evaluate(
        rule,
        panel,
        meta,
        announcements,
        start=start,
        slippage=slippage,
        min_traded_value=MIN_TRADED_VALUE,
    )
    in_time = days[0].date() <= START_BY  # a late start could be chosen to suit
    horizons = tuple(
        Judged(
            horizon=r.horizon,
            leads=r.leads,
            difference=r.difference,
            lower=lower_end(r.by_session)
            if in_time and r.leads >= NEEDED and len(r.by_session) >= SESSIONS
            else None,
        )
        for r in report.results
    )
    answer: Answer = "pass"
    if any(judged.lower is None for judged in horizons):
        answer = "not enough data"
    elif not all((j.difference or 0) > 0 and (j.lower or 0) > 0 for j in horizons):
        answer = "fail"
    return GateResult(report, horizons, answer, code)


def _code_version() -> str:
    """A hash of the code that decides a result, edits that are not committed included."""
    seen = hashlib.sha256()
    for package in ("harness", "harness_market", "harness_analysis"):
        root = Path(str(files(package)))
        for file in sorted(root.rglob("*.py")):
            seen.update(file.relative_to(root).as_posix().encode() + file.read_bytes())
    return seen.hexdigest()[:16]


def write_down(result: GateResult, *, rule: str, news_from: date | None) -> None:
    """One row under the table of ``LOG``. Rows are only ever added."""
    cells = (
        datetime.now(IST).date().isoformat(),
        rule,
        f"{result.report.slippage:.2%}",
        news_from.isoformat() if news_from else "none",
        result.report.first.isoformat(),
        result.report.last.isoformat(),
        result.report.data_version,
        result.code_version,
        result.answer,
    )
    with LOG.open("r+", encoding="utf-8") as log:  # "r+" fails rather than start a new file
        end = "" if log.read().endswith("\n") else "\n"
        log.write(f"{end}| {' | '.join(cells)} |\n")
