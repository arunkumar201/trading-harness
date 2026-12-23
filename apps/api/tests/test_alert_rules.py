"""Each alert has a runbook and tests. What the rules do is tested by scripts/test.sh alerts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parents[3]
OBSERVABILITY = ROOT / "infra/observability"
RUNBOOKS = "https://github.com/arunkumar201/trading-harness/blob/main/"
PARTS = ["## What it means", "## First check", "## Make it safe", "## End it"]


def _load(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load((OBSERVABILITY / name).read_text())
    return loaded


RULES = {
    rule["alert"]: rule
    for group in _load("alerts.yml")["groups"]
    for rule in group["rules"]
    if "alert" in rule
}


@pytest.mark.parametrize("alert", RULES)
def test_an_alert_links_to_a_complete_runbook(alert: str) -> None:
    url = RULES[alert].get("annotations", {}).get("runbook_url", "")
    assert url.startswith(f"{RUNBOOKS}docs/runbooks/"), f"{alert} has no runbook_url"
    page = (ROOT / url.removeprefix(RUNBOOKS)).read_text()
    assert page.startswith(f"# {alert}\n")
    assert [line for line in page.splitlines() if line.startswith("## ")] == PARTS
    first_check = page.split("## First check")[1].split("## ")[0]
    assert "```bash\n" in first_check, f"The first check of {alert} has no command"


@pytest.mark.parametrize("alert", RULES)
def test_an_alert_is_tested_firing_and_quiet(alert: str) -> None:
    fires = {
        bool(check["exp_alerts"])
        for test in _load("alerts_test.yml")["tests"]
        for check in test["alert_rule_test"]
        if check["alertname"] == alert
    }
    assert fires == {True, False}
