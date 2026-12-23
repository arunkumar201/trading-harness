"""Failure drills: stop, freeze, slow or fill up one part of the app and check what happens.

    uv run --all-packages python tests/drills/run.py --case redis-lost
    uv run --all-packages python tests/drills/run.py                     every case, one by one
    uv run --all-packages python tests/drills/run.py --local             without Docker
    uv run --all-packages python tests/drills/run.py --case two-core --plant no-lease

It needs Docker (Compose 2.24 or newer) and no keys. Each case starts its own throwaway copy of
the app, built from the code in this folder, and removes it afterwards. An app that is already
running is not touched. ``--local`` uses the PostgreSQL and Redis installed here instead, and
can't check the alerts of Prometheus.

``--plant`` removes a protection on purpose: the case must then fail.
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
from local import LocalStack
from stack import Failed, Stack

PLANTS = ("no-lease",)
Result = tuple[str, bool, str, str]


def run_case(
    project: str, name: str, case: Case, make: type[Stack] = Stack
) -> tuple[bool, str, str]:
    """Whether it passed, what happened, and what became of the alert."""
    stack = make(project, env=case.env, stand_ins=case.stand_ins, small_disk=case.small_disk)
    ok, note = False, "stopped before it finished"
    try:
        ok, note = True, case.run(stack)
        if not (stack.alerts or case.no_alert):
            ok, note = False, f"{note}; it neither checked an alert nor says why not"
    except Failed as failure:
        ok, note = False, str(failure)
    except subprocess.CalledProcessError as error:
        ok, note = False, described(error)
    except Exception as error:
        ok, note = False, f"{type(error).__name__}: {error}"
    finally:
        if not ok:
            keep_logs(stack, name)
        try:
            stack.down()
        except (Failed, OSError, subprocess.SubprocessError) as error:
            ok, note = False, f"{note}; not cleaned up: {error}"
    return ok, note, "; ".join(stack.alerts) or case.no_alert


def described(error: subprocess.CalledProcessError) -> str:
    return f"{' '.join(map(str, error.cmd))}: {str(error.stderr).strip()[-600:]}"


def keep_logs(stack: Stack, name: str) -> None:
    try:
        print(stack.logs(), file=sys.stderr)
    except (OSError, subprocess.SubprocessError):
        print(f"{name}: no logs", file=sys.stderr)


def table(results: list[Result]) -> str:
    width = max(len(name) for name, *_ in results)
    lines = [f"{'case':<{width}}  result  what happened | alert"]
    for name, ok, note, alert in results:
        text = f"{' '.join(note.split())} | {alert}"
        lines.append(f"{name:<{width}}  {'pass' if ok else 'FAIL':<6}  {text}")
    return "\n".join(lines)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--case", action="append", choices=list(CASES), help="default: all")
    parser.add_argument("--plant", choices=PLANTS, help="remove a protection on purpose")
    parser.add_argument("--local", action="store_true", help="processes on this computer")
    args = parser.parse_args(arguments)

    # A second Ctrl-C or a kill must still reach the clean-up.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    project = f"{os.environ.get('DRILL_PREFIX', 'drill-')}{uuid.uuid4().hex[:8]}"
    make = LocalStack if args.local else Stack
    builder = make(project)
    results: list[Result] = []
    try:
        print(f"Preparing {project}", flush=True)
        builder.build()
        for name in args.case or list(CASES):
            case = CASES[name]
            if args.plant:
                env = {**case.env, "DRILL_PLANT": args.plant}
                case = replace(case, env=env, stand_ins=True)
            print(f"Drill: {name}", flush=True)
            ok, note, alert = run_case(project, name, case, make)
            print(f"  {'pass' if ok else 'FAIL'}: {note} | {alert}", flush=True)
            results.append((name, ok, note, alert))
    finally:
        builder.remove_images()
    print("\n" + table(results))
    return 0 if all(ok for _, ok, *_ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
