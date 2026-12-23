"""The load tool finds a delay that was put there on purpose, and judges its own results.

uv run --all-packages pytest tests/load
"""

import copy
import json
import random
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import report
from servers import Failed, find
from stamps import Times

RUN = Path(__file__).parent / "run.py"


def measure(tmp_path: Path, *options: str) -> dict:
    """One short run of the command, as a person starts it."""
    try:
        find("redis-server"), find("postgres")
    except Failed as missing:
        pytest.skip(str(missing))
    out = tmp_path / "result.json"
    command = [sys.executable, str(RUN), "--seconds", "6", "--scale", "0.05"]
    command += ["--out", str(out), *options]
    done = subprocess.run(command, capture_output=True, text=True)  # noqa: S603 - our own program
    assert done.returncode == 0, done.stderr
    return json.loads(out.read_text())["runs"][0]["steps"]


def test_a_planted_sleep_shows_in_the_step_that_has_it(tmp_path):
    plain = measure(tmp_path)

    def slower(planted: dict) -> dict[str, float]:
        return {step: planted[step]["p50_ms"] - plain[step]["p50_ms"] for step in report.STEPS}

    prices = ("feed", "send", "redis", "stream", "browser")
    for plants in (("redis",), ("stream", "core")):
        options = [part for step in plants for part in ("--plant", f"{step}=50")]
        rise = slower(measure(tmp_path, *options))
        assert max(prices, key=lambda step: rise[step]) == plants[0], rise
        assert rise[plants[0]] > 45, rise
        # The step before it sends less often, so prices wait up to half of that longer there.
        assert all(rise[step] < 40 for step in prices if step != plants[0]), rise
        assert rise["tick_to_browser"] > 45, rise
        assert (rise["core"] > 45 and rise["order"] > 45) == ("core" in plants), rise


def test_percentiles_are_close_to_the_exact_ones():
    rng = random.Random(1)  # noqa: S311 - a fixed sample
    values = [rng.lognormvariate(-5, 1) for _ in range(10_000)]
    times = Times()
    for value in values:
        times.add(value)

    found, exact = times.summary(), sorted(values)

    assert found["count"] == 10_000
    for name, share in (("p50_ms", 0.5), ("p95_ms", 0.95), ("p99_ms", 0.99)):
        assert found[name] == pytest.approx(exact[int(10_000 * share) - 1] * 1000, rel=0.005)


def run(p95: float) -> dict:
    step = {"count": 5000, "p50_ms": p95 / 2, "p95_ms": p95, "p99_ms": p95 * 2, "max_ms": p95 * 3}
    return {
        "steps": {name: dict(step) for name in (*report.STEPS, report.GENERATOR)},
        "ticks_per_second": 200,
        "cpu_percent": {"api": 10},
        "busy_percent": 20,
        "stolen_percent": 0,
    }


@pytest.mark.parametrize(
    ("busy", "p99", "reason"),
    [
        (90, 90, "because: other work on the machine, 20% busy in run 1 and 90%"),
        (21, 60, "because: p50 and p99 agree"),
        (21, 90, "not explained"),
    ],
)
def test_two_runs_that_are_far_apart_say_why(busy, p99, reason):
    first, second = run(30), run(30)
    second["steps"]["send"] |= {"p95_ms": 60, "p99_ms": p99}
    second["busy_percent"] = busy

    lines = report.compare(first, second)[1:]

    assert len(lines) == len(report.STEPS)
    said = [line for line in lines if "because" in line or "explained" in line]
    assert len(said) == 1
    assert said[0].startswith(report.STEPS["send"].what)
    assert reason in said[0]


@pytest.mark.parametrize(
    ("before", "now", "fails"),
    [(10, 29, False), (10, 31, True), (0.1, 1, False), (1, 3.5, True)],
)
def test_only_a_much_slower_step_fails_the_check(before, now, fails):
    slow = copy.deepcopy(run(before))
    slow["steps"]["stream"]["p95_ms"] = now

    assert [report.STEPS["stream"].what in line for line in report.worse(slow, run(before))] == [
        True
    ] * fails


def test_a_step_that_was_never_timed_fails_the_check():
    silent = run(10)
    silent["steps"]["order"] = {"count": 0}

    assert len(report.worse(silent, run(10))) == 1
