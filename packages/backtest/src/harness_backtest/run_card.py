"""A small file that says what a run was, so that anyone can run it again and compare.

The idea and the field names follow Vibe-Trading's ``run_card`` (MIT). No code is copied.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import asdict, dataclass, fields
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from harness.construction import Sizing, VolatilityTarget, equal_weight
from harness.exchange import ExchangeRules
from harness.market import MarketDataProvider
from harness.paper import RiskLimits
from harness.research import BacktestSpec
from harness.strategy import Strategy

from harness_backtest.bands import BandRow, PriceBands
from harness_backtest.engine import RunResult, run_backtest
from harness_backtest.replay import IndexUniverse
from harness_backtest.strategy import RankedStrategy
from harness_backtest.versions import Versions

FORMAT = 1
SEED = 42


@dataclass(frozen=True, slots=True)
class RunCard:
    spec: dict[str, Any]
    """Everything ``run_backtest`` was told, except the prices and the index lists themselves."""
    versions: Versions
    commit: str | None
    """The git commit of the code, or None outside a clone. ``versions.code`` always works."""
    uncommitted: bool | None
    """Whether files that git knows were changed since that commit."""
    seed: int
    """For the resampling behind the report's Sharpe range. A run itself uses no chance."""
    started_at: datetime
    finished_at: datetime
    result_hash: str

    def to_json(self) -> str:
        times = {k: getattr(self, k).isoformat() for k in ("started_at", "finished_at")}
        return json.dumps({"format": FORMAT, **asdict(self), **times}, indent=2, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> RunCard:
        saved = json.loads(text)
        if not isinstance(saved, dict) or saved.pop("format", None) != FORMAT:
            raise ValueError("this is not a run card that this version can read")
        names = {f.name for f in fields(cls)}
        if set(saved) != names or not isinstance(saved["spec"], dict):
            raise ValueError(f"a run card has exactly these parts: {', '.join(sorted(names))}")
        times = {k: datetime.fromisoformat(saved[k]) for k in ("started_at", "finished_at")}
        return cls(**{**saved, **times, "versions": Versions(**saved["versions"])})


def result_hash(result: RunResult) -> str:
    """The same for two runs with the same outcome, whatever code or data they came from."""
    outcome = {k: v for k, v in result.to_state().items() if k not in ("versions", "spec")}
    return hashlib.sha256(json.dumps(outcome, sort_keys=True).encode()).hexdigest()


def run_card(result: RunResult, *, seed: int = SEED) -> RunCard:
    commit, uncommitted = _commit()
    return RunCard(
        spec=result.spec,
        versions=result.versions,
        commit=commit,
        uncommitted=uncommitted,
        seed=seed,
        started_at=result.started_at,
        finished_at=result.finished_at,
        result_hash=result_hash(result),
    )


@dataclass(frozen=True, slots=True)
class Rerun:
    same: bool
    changed: list[str]
    """Which of ``versions`` differ from the card's: where to look when ``same`` is False."""
    result: RunResult


def rerun(
    card: RunCard,
    source: MarketDataProvider,
    *,
    strategy: Strategy | None = None,
    sizing: Sizing | None = None,
    universe: IndexUniverse | None = None,
    rules: ExchangeRules | None = None,
) -> Rerun:
    """Do the run of ``card`` again on ``source`` and compare the outcome.

    A built-in strategy and sizing rule are made from the card. Pass any other one yourself, as new
    as it was before the first run. Pass the ``universe`` and the ``rules`` too if the run had them.
    """
    spec = card.spec
    if spec["account"] != "backtest":
        raise ValueError("the run used an account of its own, which a run card can't describe")
    if spec["universe"] != (None if universe is None else universe.index):
        raise ValueError(f"the run's universe was {spec['universe']}; pass the same one")
    if spec.get("rules", False) != (rules is not None):
        raise ValueError("pass the exchange's rules if the run had them, and only then")
    result = run_backtest(
        source,
        strategy or _strategy(spec["strategy"]),
        sizing=sizing or _sizing(spec["sizing"]),
        start=date.fromisoformat(spec["start"]),
        end=date.fromisoformat(spec["end"]),
        starting_cash=Decimal(spec["starting_cash"]),
        limits=RiskLimits.model_validate(spec["limits"]),
        bands=_bands(spec["bands"]),
        slippage_bps=spec["slippage_bps"],
        costs=spec.get("costs", "zerodha"),  # a card from before brokers could be picked
        universe=universe,
        rules=rules,
    )
    for name in ("strategy", "sizing"):
        if result.spec[name] != spec[name]:
            raise ValueError(f"the run's {name} was {spec[name]}, not {result.spec[name]}")
    old, new = asdict(card.versions), asdict(result.versions)
    return Rerun(
        same=result_hash(result) == card.result_hash,
        changed=[name for name in old if old[name] != new[name]],
        result=result,
    )


def _strategy(saved: dict[str, Any]) -> Strategy:
    if saved["type"] != RankedStrategy.__name__:
        raise ValueError(f"pass the strategy {saved['id']}: a run card can't make it")
    return RankedStrategy(BacktestSpec.model_validate(saved["settings"]))


def _sizing(saved: dict[str, Any]) -> Sizing:
    if saved["type"] == equal_weight.__name__:
        return equal_weight
    if saved["type"] == VolatilityTarget.__name__:
        return VolatilityTarget(**saved["settings"])
    raise ValueError(f"pass the sizing rule {saved['type']}: a run card can't make it")


def _bands(saved: dict[str, Any]) -> PriceBands:
    def band(text: str | None) -> Decimal | None:
        return None if text is None else Decimal(text)

    rows = [BandRow(symbol, date.fromisoformat(day), band(b)) for symbol, day, b in saved["rows"]]
    return PriceBands(rows, band(saved["default"]))


def _commit() -> tuple[str | None, bool | None]:
    here = Path(__file__)

    def git(*arguments: str) -> str:
        command = ["git", "-C", str(here.parent), *arguments]
        # A fixed command, with nothing from outside in it.
        done = subprocess.run(command, capture_output=True, text=True, timeout=5, check=True)  # noqa: S603
        return done.stdout.strip()

    try:
        git("ls-files", "--error-unmatch", here.name)  # not some other clone around a .venv
        changed = git("status", "--porcelain", "--untracked-files=no")
        return git("rev-parse", "HEAD"), bool(changed)
    except (OSError, subprocess.SubprocessError):
        return None, None
