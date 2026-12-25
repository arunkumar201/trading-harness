"""Every training run and pass or fail for each horizon, in Markdown. It holds no price.

The rules are in docs/models/pass-rules.md.
"""

from __future__ import annotations

from pathlib import Path

from . import rules
from .challengers import CHECK as CORE_CHECK
from .evaluate import BASELINES, EQUAL_WEIGHT
from .registry import FileModelRegistry
from .runs import Run, load_runs, unreadable_runs
from .types import DEFAULT_SPECS, DataKind, Head

_DATA = {
    "no_survivorship_bias": "stocks that left the exchange are missing",
    "no_lookahead": "a feature used what was not known on that day",
    "renamed_stocks_joined": "renamed stocks are not joined",
}
_SCORES = {
    "ranks_stocks": "does not put the stocks in a useful order",
    "profitable_after_costs": "its picks do not make money after costs",
    "picks_beat_universe": "its picks do no better than the average stock",
    CORE_CHECK: "the extra inputs do not earn more after costs",
}


def report(folder: str | Path) -> str:
    runs, broken = load_runs(folder), unreadable_runs(folder)
    lines = [
        "# Forecast model runs",
        "",
        "Every training run in this folder is listed, the failed and the crashed ones too."
        " No price is shown. The rules for passing are in [pass-rules.md](pass-rules.md).",
        "",
    ]
    if not rules.RENAMES_JOINED:
        lines += [
            "**Renamed stocks are not joined.** A renamed stock counts as one that left with a"
            " loss, and as a new one without history. No horizon can pass until they are joined.",
            "",
        ]
    lines += [
        "## By horizon",
        "",
        "| Trading days | Verdict | Why | Deciding run |",
        "|---|---|---|---|",
        *(_verdict(spec.horizon, runs, len(broken)) for spec in DEFAULT_SPECS),
        "",
        "## Every run",
        "",
        _count(runs, len(broken)),
    ]
    for run in runs:
        lines += ["", *_section(run)]
    for name in broken:
        lines += ["", f"### {name}", "", "- FAIL: the record of this run can't be read"]
    recorded = {run.model_id for run in runs}
    cards = FileModelRegistry(Path(folder) / "models").list()
    if unrecorded := sorted(card.model_id for card in cards if card.model_id not in recorded):
        lines += ["", f"Saved models without a run record: {', '.join(unrecorded)}"]
    return "\n".join(lines) + "\n"


def _passed(run: Run) -> bool:
    return run.state == "done" and bool(run.checks) and all(c.passed for c in run.checks)


def _decides(run: Run) -> bool:
    """Whether it answered for real prices: with figures, or that there is too little history."""
    real = run.data is None or run.data.kind is DataKind.REAL
    return real and (run.state == "done" or run.too_short)


def _verdict(horizon: int, runs: list[Run], damaged: int) -> str:
    answered = [run for run in runs if run.spec.horizon == horizon and _decides(run)]
    if not answered:
        return f"| {horizon} | FAIL | no run on real prices gave an answer | |"
    newest = answered[-1]
    why = _reasons(newest) or ["every check passed"]
    if len(answered) > 1:
        why.append(f"{sum(map(_passed, answered))} of {len(answered)} real runs passed")
    if damaged:
        records = f"{damaged} run record{'' if damaged == 1 else 's'}"
        why.insert(0, f"{records} can't be read, so a newer run may have failed")
    said = "PASS" if _passed(newest) and not damaged else "FAIL"
    return f"| {horizon} | {said} | {_cell('; '.join(why))} | {newest.run_id} |"


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "/").split())


def _reasons(run: Run) -> list[str]:
    """In plain words why a run did not pass."""
    if run.state == "started":
        return ["did not finish: stopped, crashed or still running"]
    failed = {check.name: check.detail for check in run.checks if not check.passed}
    made_up = run.data is not None and run.data.kind is DataKind.SAMPLE
    found = ["the prices are made up"] if made_up else []
    failed.pop("real_data", None)
    if run.too_short:
        said = run.error.partition(": ")[2].removeprefix("not enough history: ")
        return [*found, f"not enough history: {said}"]
    if run.state == "failed":
        return [*found, f"the run failed ({run.error})"]
    short = failed.pop("enough_test_data", None)
    if short:
        found.append(f"not enough history: {short}")
    found += [words for name, words in _DATA.items() if failed.pop(name, None) is not None]
    if settings := failed.pop("settings_follow_the_rules", None):
        found.append(settings)
    # With too few test days the scores have no ranges, so they say nothing.
    return found if short else [*found, *_score_reasons(failed)]


def _score_reasons(failed: dict[str, str]) -> list[str]:
    heads = [head.value for head in Head]
    money = [
        rule
        for rule in (*BASELINES, EQUAL_WEIGHT)
        if {f"beats_{rule}_after_costs", f"beats_{rule}_in_most_periods"} & failed.keys()
    ]
    error = [rule for rule in BASELINES if any(f"{h}_beats_{rule}" in failed for h in heads)]
    chances = [head for head in heads if f"{head}_calibrated" in failed]
    found = []
    if money:
        found.append(f"does not beat after costs: {', '.join(money)}")
    if error:
        found.append(f"does not forecast better than: {', '.join(error)}")
    if chances:
        found.append(f"its chances do not match what happened: {', '.join(chances)}")
    found += [words for name, words in _SCORES.items() if name in failed]
    known = {*_SCORES, *(f"{h}_calibrated" for h in heads)}
    for rule in (*BASELINES, EQUAL_WEIGHT):
        known |= {f"beats_{rule}_after_costs", f"beats_{rule}_in_most_periods"}
        known |= {f"{h}_beats_{rule}" for h in heads}
    # A check added later is shown by name rather than left out.
    return found + [f"failed {name}: {said}" for name, said in failed.items() if name not in known]


def _count(runs: list[Run], broken: int) -> str:
    states = [run.state for run in runs]
    made = len(runs) + broken
    text = (
        f"{made} run{'' if made == 1 else 's'}: {states.count('done')} finished, "
        f"{states.count('failed')} failed, {states.count('started')} did not finish"
    )
    return f"{text}, {broken} unreadable" if broken else text


def _section(run: Run) -> list[str]:
    result = "PASS" if _passed(run) else "FAIL: " + "; ".join(_reasons(run))
    lines = [
        f"### {run.run_id}",
        "",
        f"- Horizon in trading days: {run.spec.horizon}, target {run.spec.target:g},"
        f" loss {run.spec.loss:g}",
        f"- Result: {_cell(result)}",
    ]
    if data := run.data:
        lines += [
            f"- Data: {data.kind.value}, {_cell(data.source)}. {data.stocks} stocks over"
            f" {data.days} trading days, {data.first_day} to {data.last_day}."
            f" {data.stocks_left} left the exchange, {data.days_without_a_trade} days without a"
            f" trade, {data.large_moves_accepted} large moves accepted as real. Splits and bonuses"
            " are adjusted before training and are not counted here.",
            f"- Data version: `{data.fingerprint}`",
        ]
    versions = ", ".join(f"{name} {version}" for name, version in run.library_versions.items())
    lines += [
        f"- Code: commit `{run.commit or 'unknown'}`, package `{run.code_version[:16]}`",
        f"- Libraries: {versions}",
        f"- Settings: years {run.years or 'not said'}, features {run.settings.get('features')},"
        f" most_stocks {run.settings.get('most_stocks')}, seed {run.settings.get('seed')}."
        " All of them are in the run's record.",
    ]
    if run.model_id:
        lines.append(f"- Model: `{run.model_id}`")
    return lines


__all__ = ["report"]
