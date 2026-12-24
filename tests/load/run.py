"""Puts the price path and the order path under load, and says how long each step took.

    uv run --all-packages python tests/load/run.py                            the full load
    uv run --all-packages python tests/load/run.py --seconds 30 --scale 0.1   a quick look
    uv run --all-packages python tests/load/run.py --repeat 2                 and compare the runs
    uv run --all-packages python tests/load/run.py --plant redis=50           lose 50 ms in a step

Needs redis-server and PostgreSQL on this machine. It starts its own copies and stops them again.
Prices are made up and orders are paper orders in a database that is deleted. docs/performance.md
explains the steps and has the results.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from datetime import time as day_time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import report
from harness.market import SyntheticProvider
from harness_market.session import IST
from servers import PARTS, Failed, Servers, find, started

ROOT = Path(__file__).resolve().parents[2]
PLANTS = ("send", "redis", "stream", "core")
WARM_UP = 5.0
_DROPPED_IN = ("feed", "send", "redis", "stream", "browser", "order")


def settings(args: argparse.Namespace) -> dict[str, Any]:
    clients = max(1, round(args.clients * args.scale))
    return {
        "seconds": args.seconds,
        "stocks": args.stocks,
        "ticks_per_second": args.ticks * args.scale,
        "clients": clients,
        "watch": min(args.watch, args.stocks),
        "orders_per_second": args.orders,
        "plant": dict(args.plant),
        # Only when asked for, so that results without it can still be compared.
        **({"old_orders": args.old_orders} if args.old_orders else {}),
    }


def ahead() -> float:
    """Seconds from now to 10:00 on the last finished trading day, for the feed's clock."""
    day = SyntheticProvider().last_session()
    return datetime.combine(day, day_time(10), IST).timestamp() - time.time()


def processor_time() -> tuple[float, float, float]:
    """Total, idle and stolen, of all processors. Zeros where there is no /proc."""
    try:
        numbers = [float(n) for n in Path("/proc/stat").read_text().split("\n")[0].split()[1:9]]
    except OSError:
        return 0.0, 0.0, 0.0
    return sum(numbers), numbers[3] + numbers[4], numbers[7]


def measure(setup: dict[str, Any]) -> dict[str, Any]:
    with started({**setup, "ahead": ahead()}) as servers:
        time.sleep(WARM_UP)
        servers.check()
        before = processor_time()
        servers.signal(signal.SIGUSR1)
        until = time.monotonic() + setup["seconds"]
        while time.monotonic() < until:
            time.sleep(min(1.0, max(0.0, until - time.monotonic())))
            servers.check()
        servers.signal(signal.SIGUSR2)
        total, idle, stolen = (b - a for a, b in zip(before, processor_time(), strict=True))
        return collect(servers, setup) | {
            "busy_percent": round(100 * (1 - idle / total), 1) if total else 0.0,
            "stolen_percent": round(100 * stolen / total, 1) if total else 0.0,
        }


def collect(servers: Servers, setup: dict[str, Any]) -> dict[str, Any]:
    steps: dict[str, Any] = {name: {"count": 0} for name in (*report.STEPS, report.GENERATOR)}
    counts: dict[str, int] = {}
    used = {}
    for part in PARTS:
        file = servers.folder / f"{part}.json"
        servers.wait(part, file.exists)
        found = json.loads(file.read_text())
        steps |= found["steps"]
        counts |= found["counts"]
        used[part] = found["cpu_percent"]
    for step in _DROPPED_IN:
        steps[step]["dropped"] = max(0, counts.get(f"{step}_dropped", 0))
    return {
        "steps": steps,
        "ticks_per_second": round(counts.get("ticks", 0) / setup["seconds"], 1),
        "cpu_percent": used,
    }


def output(*command: str) -> str:
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True).stdout.strip()  # noqa: S603


def machine() -> dict[str, Any]:
    processor = platform.processor()
    if (info := Path("/proc/cpuinfo")).exists():
        names = [line for line in info.read_text().splitlines() if line.startswith("model name")]
        processor = names[0].partition(": ")[2] if names else processor
    return {
        "processor": processor,
        "processors": os.cpu_count(),
        "memory_gb": round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1),
        "system": platform.platform(),
        "python": platform.python_version(),
        "redis": output(find("redis-server"), "--version").split()[2].removeprefix("v="),
        "postgres": output(find("postgres"), "--version").split()[2],
    }


def _plant(text: str) -> tuple[str, float]:
    step, _, milliseconds = text.partition("=")
    if step not in PLANTS:
        raise argparse.ArgumentTypeError(f"pick one of {', '.join(PLANTS)}, such as redis=50")
    return step, float(milliseconds)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add = parser.add_argument
    add(
        "--seconds", type=float, default=600, help="how long to measure, after 5 seconds to warm up"
    )
    add("--scale", type=float, default=1, help="of the ticks and the clients, such as 0.1")
    add("--ticks", type=float, default=2000, help="a second, for all stocks together")
    add("--stocks", type=int, default=500)
    add("--clients", type=int, default=50, help="open price streams")
    add("--watch", type=int, default=50, help="stocks in each stream")
    add("--orders", type=float, default=2, help="a second. The scale doesn't change it")
    add("--old-orders", type=int, default=0, help="finished ones in the account at the start")
    add("--repeat", type=int, default=1, help="runs, each compared with the first")
    add("--plant", type=_plant, action="append", default=[], metavar="STEP=MS")
    add("--out", type=Path, help="where to write the result as JSON")
    add("--check", type=Path, metavar="FILE", help="fail when far slower than this stored result")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so that what we started is stopped
    setup = settings(args)
    baseline = json.loads(args.check.read_text()) if args.check else None
    if baseline and baseline["settings"] != {**setup, "plant": {}}:
        parser.error(f"{args.check} was measured with other settings: {baseline['settings']}")
    result: dict[str, Any] = {
        "commit": output("git", "rev-parse", "--short=8", "HEAD"),
        "changed": bool(output("git", "status", "--porcelain")),
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": machine(),
        "settings": setup,
        "runs": [],
    }
    print(json.dumps({"machine": result["machine"], "settings": setup}, indent=2), flush=True)
    try:
        for number in range(1, args.repeat + 1):
            run = measure(setup)
            result["runs"].append(run)
            print(f"\nRun {number}\n{report.table(run)}", flush=True)
            if number > 1:
                print("\n" + "\n".join(report.compare(result["runs"][0], run)), flush=True)
    except Failed as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n")
    slower = report.worse(result["runs"][-1], baseline["runs"][0]) if baseline else []
    for line in slower:
        print(f"Too slow: {line}", file=sys.stderr)
    return 1 if slower else 0


if __name__ == "__main__":
    sys.exit(main())
