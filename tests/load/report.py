"""Turns what the processes measured into a table, a comparison and a pass or a fail."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Step:
    what: str
    target: float | None = None
    """The budget for the 99th percentile, in milliseconds."""


# In the order in which a price, and then an order, goes through them.
STEPS = {
    "feed": Step("market: checks, bars, newest price"),
    "send": Step("market: wait for the next message to Redis"),
    "redis": Step("Redis, and into the API's table"),
    "stream": Step("API: wait for the next event, and make it"),
    "browser": Step("to the browser, and read"),
    "tick_to_reader": Step("TOTAL tick received to another process", 20),
    "tick_to_browser": Step("TOTAL tick received to the browser", 100),
    "risk": Step("core: risk decision in memory", 2),
    "core": Step("core: order taken to saved"),
    "order": Step("TOTAL order request to saved and answered", 50),
}
GENERATOR = "generator"
FAR = 0.20
"""Two runs that differ by more than this at p95 need a reason."""
WORSE = 3
NOISE_MS = 2.0
"""A step may always get this much slower: three times almost nothing is still almost nothing."""


def table(run: dict[str, Any]) -> str:
    lines = [f"{'':44}{'p50':>9}{'p95':>9}{'p99':>9}  {'target':<11}{'timed':>9}{'dropped':>9}"]
    for name, step in STEPS.items():
        found = run["steps"][name]
        if not found["count"]:
            lines.append(f"{step.what:44}  nothing was timed")
            continue
        target = ""
        if step.target is not None:
            target = f"{step.target:g} {'ok' if found['p99_ms'] <= step.target else 'MISSED'}"
        dropped = found.get("dropped", "")
        lines.append(
            f"{step.what:44}{found['p50_ms']:9.2f}{found['p95_ms']:9.2f}{found['p99_ms']:9.2f}"
            f"  {target:<11}{found['count']:9}{dropped:>9}"
        )
    late = run["steps"][GENERATOR]
    processors = ", ".join(f"{name} {used:g}%" for name, used in run["cpu_percent"].items())
    return "\n".join(
        [
            *lines,
            "Milliseconds. The target is for p99. Dropped: refused by the market, replaced by a "
            "newer price while it waited, or lost on the way.",
            f"The generator made {run['ticks_per_second']:g} ticks a second, "
            f"and handed them over {late.get('p99_ms', 0):g} ms late at p99.",
            f"Of one processor: {processors}. The machine was {run['busy_percent']:g}% busy, and "
            f"{run['stolen_percent']:g}% was taken by others on the same host.",
        ]
    )


def compare(first: dict[str, Any], second: dict[str, Any]) -> list[str]:
    """How far two runs are apart at p95. Says what is known about each that is far apart."""
    lines = []
    for name, step in STEPS.items():
        times = [run["steps"][name] for run in (first, second)]
        if not all(found["count"] for found in times):
            lines.append(f"{step.what:44}  not timed in both runs")
            continue
        apart = _apart(times, "p95_ms")
        line = f"{step.what:44}{times[0]['p95_ms']:9.2f}{times[1]['p95_ms']:9.2f}{apart:8.0%}"
        lines.append(line if apart < FAR else f"{line}  {_why(name, first, second)}")
    return [f"{'p95 in milliseconds':44}{'run 1':>9}{'run 2':>9}{'apart':>8}", *lines]


def _apart(times: list[dict[str, float]], name: str) -> float:
    one, two = (found[name] for found in times)
    return abs(one - two) / min(one, two)


def _why(name: str, *runs: dict[str, Any]) -> str:
    """Only what was measured. The load itself is the same in both runs, so a busier machine means
    other work."""
    times = [run["steps"][name] for run in runs]
    fewest = min(found["count"] for found in times)
    if abs(times[0]["p95_ms"] - times[1]["p95_ms"]) < 1:
        return "because: under 1 ms apart, which is less than one late wake-up of a process"
    if fewest < 1000:
        return f"because: p95 of {fewest} samples rests on the slowest {max(1, fewest // 20)}"
    busy = [run["busy_percent"] + run["stolen_percent"] for run in runs]
    seen = f"{busy[0]:.0f}% busy in run 1 and {busy[1]:.0f}% in run 2"
    if abs(busy[0] - busy[1]) >= 5:
        return f"because: other work on the machine, {seen}"
    if all(_apart(times, name) < FAR for name in ("p50_ms", "p99_ms")):
        low, high = times[0]["p50_ms"], times[0]["p99_ms"]
        return (
            f"because: p50 and p99 agree, near {low:.1f} and {high:.1f} ms, and p95 lies on the "
            "jump between them, so a few more slow prices move it"
        )
    return f"not explained: the machine was {seen}. Run it again"


def worse(run: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """The steps that are far slower than the stored run. Shared CI machines vary, so a little
    slower says nothing."""
    found = []
    for name, step in STEPS.items():
        now, before = run["steps"][name].get("p95_ms"), baseline["steps"][name]["p95_ms"]
        if now is None:
            found.append(f"{step.what}: nothing was timed")
        elif now > before * WORSE and now > before + NOISE_MS:
            found.append(f"{step.what}: p95 is {now:g} ms, and was {before:g} ms")
    return found
