"""Fails on a dependency with a serious known hole or a license that policy.toml does not allow.

    OSV_SCANNER=path/to/osv-scanner python3 infra/supply-chain/check_deps.py [lock files]

It sends package names and versions to osv.dev and deps.dev.
"""

import datetime
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).parent
LOCKFILES = ["uv.lock", "apps/web/pnpm-lock.yaml"]


def policy_problems(policy: dict, today: datetime.date) -> list[str]:
    found = []
    for entry in policy.get("exception", []):
        name = entry.get("id", "(no id)")
        if not (entry.get("id") and entry.get("reason")):
            found.append(f"exception {name} needs an id and a reason")
        until = entry.get("until")
        if not isinstance(until, datetime.date):
            found.append(f"exception {name} needs an end date: until = YYYY-MM-DD")
        elif until < today:
            found.append(f"exception {name} ended on {until}")
    return found


def scan_problems(scan: dict, policy: dict, local: set[str], today: datetime.date) -> list[str]:
    """`scan` is osv-scanner's JSON. `local` names our own packages, which have no license."""
    excused = {
        e.get("id")
        for e in policy.get("exception", [])
        if isinstance(e.get("until"), datetime.date) and e["until"] >= today
    }
    found = []
    for result in scan.get("results", []):
        for item in result["packages"]:
            package = item["package"]
            name = f"{package['name']}@{package['version']}"
            licenses = item.get("licenses")
            if not licenses:
                found.append(f"{name}: the scanner reported no license")
            denied = item.get("license_violations") or []
            ours = package["ecosystem"] == "PyPI" and package["name"] in local
            if denied and name not in excused and not (ours and denied == ["UNKNOWN"]):
                text = ", ".join(denied)
                note = " (LGPL needs the owner's decision)" if "LGPL" in text else ""
                found.append(f"{name}: license {text} is not allowed{note}")
            for group in item.get("groups", []):
                ids = group["ids"] + group.get("aliases", [])
                score = group.get("max_severity")
                # An advisory with no score counts: malicious packages have none.
                if score and float(score) < policy["fail_severity"]:
                    continue
                if not excused.intersection(ids):
                    holes = ", ".join(group["ids"])
                    found.append(f"{name}: {holes}, severity {score or 'unknown'}")
    return found


def local_packages(lockfile: Path) -> set[str]:
    packages = tomllib.loads(lockfile.read_text(encoding="utf-8")).get("package", [])
    return {p["name"] for p in packages if {"editable", "virtual"} & p.get("source", {}).keys()}


def main(lockfiles: list[str]) -> int:
    policy = tomllib.loads((HERE / "policy.toml").read_text(encoding="utf-8"))
    command = [os.environ.get("OSV_SCANNER", "osv-scanner"), "scan", "source", "--all-packages"]
    command += [f"--licenses={','.join(policy['allowed'])}", "--format=json"]
    command += [f"--lockfile={f}" for f in lockfiles]
    run = subprocess.run(command, stdout=subprocess.PIPE, text=True, check=False)  # noqa: S603
    # 0 is clean and 1 is findings. Anything else means the scan did not finish.
    if run.returncode not in (0, 1):
        print(f"osv-scanner failed with exit code {run.returncode}")
        return 1
    scan = json.loads(run.stdout)
    today = datetime.datetime.now(datetime.UTC).date()
    local: set[str] = set()
    for lockfile in lockfiles:
        if Path(lockfile).name == "uv.lock":
            local |= local_packages(Path(lockfile))
    found = policy_problems(policy, today) + scan_problems(scan, policy, local, today)
    if len(scan.get("results", [])) != len(lockfiles):
        found.append("a lock file was not scanned")
    print("\n".join(found) or "Dependencies pass the policy")
    return bool(found)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or LOCKFILES))
