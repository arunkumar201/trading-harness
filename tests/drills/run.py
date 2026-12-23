"""Failure drills: stop, slow or fill up one part of the app and check what happens.

    uv run --all-packages python tests/drills/run.py --case redis-lost
    uv run --all-packages python tests/drills/run.py                     every case, one by one
    uv run --all-packages python tests/drills/run.py --case two-core --plant no-version-check

It needs Docker (Compose 2.24 or newer) and no keys. Each case starts its own throwaway copy of
the app, built from the code in this folder, and removes it afterwards. An app that is already
running is not touched.

``--plant`` removes a protection on purpose: the case must then fail.

"core" is the API process for now: it holds the paper account. When the separate core process
and its lease exist (#50), ``core-killed`` and ``two-core`` must aim at them.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import uuid
from dataclasses import replace

from cases import CASES, Case
from stack import Failed, Stack

PLANTS = ("no-version-check",)


def run_case(project: str, name: str, case: Case) -> tuple[bool, str]:
    stack = Stack(project, env=case.env, stand_ins=case.stand_ins, small_disk=case.small_disk)
    ok, note = False, "stopped before it finished"
    try:
        ok, note = True, case.run(stack)
    except Failed as failure:
        ok, note = False, str(failure)
    except subprocess.CalledProcessError as error:
        ok, note = False, f"docker {' '.join(error.cmd)}: {error.stderr.strip()[-600:]}"
    except Exception as error:
        ok, note = False, f"{type(error).__name__}: {error}"
    finally:
        if not ok:
            keep_logs(stack, name)
        try:
            stack.down()
        except (Failed, subprocess.CalledProcessError) as error:
            ok, note = False, f"{note}; not cleaned up: {error}"
    return ok, note


def keep_logs(stack: Stack, name: str) -> None:
    try:
        print(stack.compose("logs", "--tail", "40", "api", "postgres"), file=sys.stderr)
    except subprocess.CalledProcessError:
        print(f"{name}: no logs", file=sys.stderr)


def table(results: list[tuple[str, bool, str]]) -> str:
    width = max(len(name) for name, _, _ in results)
    lines = [f"{'case':<{width}}  result  what happened"]
    for name, ok, note in results:
        lines.append(f"{name:<{width}}  {'pass' if ok else 'FAIL':<6}  {' '.join(note.split())}")
    return "\n".join(lines)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--case", action="append", choices=list(CASES), help="default: all")
    parser.add_argument("--plant", choices=PLANTS, help="remove a protection on purpose")
    args = parser.parse_args(arguments)

    # A second Ctrl-C or a kill must still reach the clean-up.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    project = f"{os.environ.get('DRILL_PREFIX', 'drill-')}{uuid.uuid4().hex[:8]}"
    builder = Stack(project)
    print(f"Building the image for {project}", flush=True)
    builder.compose("build", "api", timeout=1800)

    results = []
    try:
        for name in args.case or list(CASES):
            case = CASES[name]
            if args.plant:
                env = {**case.env, "DRILL_PLANT": args.plant}
                case = replace(case, env=env, stand_ins=True)
            print(f"Drill: {name}", flush=True)
            ok, note = run_case(project, name, case)
            print(f"  {'pass' if ok else 'FAIL'}: {note}", flush=True)
            results.append((name, ok, note))
    finally:
        subprocess.run(  # noqa: S603
            ["docker", "image", "rm", f"trading-harness/api:{project}"],  # noqa: S607
            capture_output=True,
            check=False,
        )
    print("\n" + table(results))
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
