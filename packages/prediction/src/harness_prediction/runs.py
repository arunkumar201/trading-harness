"""Every training run, written down before it starts, so that none can be left out.

    <folder>/runs/<run id>.json    what was asked, on which data and code, and how it ended
    <folder>/inputs/<hash>.npz     the exact prices it used, see inputs.py
    <folder>/models/<model id>/    the model and its test report, see registry.py

A run that never said how it ended was stopped or has crashed, or is still running.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import AwareDatetime, ValidationError

from .data import DataQualityError, MarketData, NotEnoughHistory
from .engine import ReproductionError, library_versions, reproduce, source_fingerprint, train
from .evaluate import TrainSettings
from .inputs import InputStore
from .registry import FileModelRegistry
from .types import DataKind, ForecastSpec, ModelCard, Record, ReleaseCheck

_RUN_ID = re.compile(r"[0-9A-Za-z-]{1,64}")


class DataFacts(Record):
    """What the prices of a run held. No price is in here."""

    fingerprint: str
    kind: DataKind
    source: str
    first_day: date
    last_day: date
    days: int
    stocks: int
    stocks_left: int
    days_without_a_trade: int
    """Summed over the stocks, while each was a member."""
    large_moves_accepted: int


class Run(Record):
    run_id: str
    started_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    spec: ForecastSpec
    settings: dict[str, Any]
    code_version: str
    """A hash of this package's source, which a repeat must match."""
    commit: str
    library_versions: dict[str, str]
    years: int | None = None
    """Of history that was asked for. None when the caller did not say."""
    state: Literal["started", "done", "failed"] = "started"
    data: DataFacts | None = None
    model_id: str | None = None
    checks: tuple[ReleaseCheck, ...] = ()
    error: str = ""
    too_short: bool = False


def recorded_train(
    folder: str | Path,
    spec: ForecastSpec,
    settings: TrainSettings,
    load: Callable[[], MarketData],
    *,
    commit: str = "",
    years: int | None = None,
    threads: int = 4,
) -> ModelCard:
    """``engine.train`` with a record of the run, also when loading or training fails.

    ``load`` gets the prices. It runs inside the record, so that data that is refused counts too.
    """
    folder = Path(folder)
    started = datetime.now(UTC)
    run = Run(
        run_id=f"{started:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}",
        started_at=started,
        spec=spec,
        settings=settings.model_dump(mode="json"),
        code_version=source_fingerprint(),
        commit=_commit(commit),
        library_versions=library_versions(),
        years=years,
    )
    _write(folder, run)
    try:
        data = load()
        InputStore(folder / "inputs").save(data)
        run = run.model_copy(update={"data": _facts(data)})
        _write(folder, run)
        registry = FileModelRegistry(folder / "models")
        card = train(data, spec, settings, registry, threads=threads)
    except BaseException as error:
        # Only our own messages are sure to hold no price.
        ours = isinstance(error, DataQualityError | NotEnoughHistory)
        failure = {
            "state": "failed",
            "finished_at": datetime.now(UTC),
            "error": f"{type(error).__name__}: {error}" if ours else type(error).__name__,
            "too_short": isinstance(error, NotEnoughHistory),
        }
        _write(folder, run.model_copy(update=failure))
        raise
    done = {
        "state": "done",
        "finished_at": datetime.now(UTC),
        "model_id": card.model_id,
        "checks": card.checks,
    }
    _write(folder, run.model_copy(update=done))
    return card


def reproduce_run(folder: str | Path, run_id: str, *, threads: int = 4) -> ModelCard:
    """Train again from what a run saved. ``ReproductionError`` when a figure differs."""
    folder = Path(folder)
    path = folder / "runs" / f"{run_id}.json"
    if not _RUN_ID.fullmatch(run_id) or not path.is_file():
        raise ReproductionError(f"there is no run {run_id[:80]} here")
    run = Run.model_validate_json(path.read_bytes())
    if run.data is None or run.model_id is None:
        why = run.error or "it did not finish"
        raise ReproductionError(f"run {run_id} gave no figures to compare: {why}")
    data = InputStore(folder / "inputs").load(run.data.fingerprint)
    card = reproduce(data, run.model_id, FileModelRegistry(folder / "models"), threads=threads)
    # That compared the model. The report reads the record, so it has to say the same.
    # The count of accepted moves is left out: it does not change the prices or their hash.
    facts = _facts(data).model_copy(update={"large_moves_accepted": run.data.large_moves_accepted})
    same = {
        "checks": run.checks == card.checks,
        "spec": run.spec == card.spec,
        "settings": run.settings == card.settings,
        "data": run.data == facts,
    }
    if edited := [part for part, held in same.items() if not held]:
        raise ReproductionError(
            f"the record of run {run_id} differs from its model or prices in: {', '.join(edited)}"
        )
    return card


def load_runs(folder: str | Path) -> list[Run]:
    """Every readable run, oldest first."""
    found = [run for _, run in _records(Path(folder)) if run is not None]
    return sorted(found, key=lambda run: (run.started_at, run.run_id))


def unreadable_runs(folder: str | Path) -> list[str]:
    """Records that are damaged. They are still runs that were made."""
    return [name for name, run in _records(Path(folder)) if run is None]


def _records(folder: Path) -> list[tuple[str, Run | None]]:
    found: list[tuple[str, Run | None]] = []
    for path in sorted((folder / "runs").glob("*.json")):
        try:
            found.append((path.stem, Run.model_validate_json(path.read_bytes())))
        except (OSError, ValidationError):
            found.append((path.stem, None))
    return found


def _write(folder: Path, run: Run) -> None:
    target = folder / "runs" / f"{run.run_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_suffix(".tmp")
    staging.write_text(run.model_dump_json(indent=2))
    staging.replace(target)


def _facts(data: MarketData) -> DataFacts:
    days = data.sessions
    names = sorted(data.members["instrument_id"].unique())
    keys = pd.MultiIndex.from_product([names, days], names=["instrument_id", "session"])
    member = keys.to_frame(index=False)
    member = member[data.membership(member)]
    # A stock that has left the exchange misses no days after that.
    left = data.delistings.set_index("instrument_id")["last_session"]
    member = member[~(member["session"] > member["instrument_id"].map(left))]
    traded = pd.MultiIndex.from_frame(data.bars[["instrument_id", "session"]])
    return DataFacts(
        fingerprint=data.fingerprint(),
        kind=data.kind,
        source=data.source,
        first_day=days[0].date(),
        last_day=days[-1].date(),
        days=len(days),
        stocks=len(names),
        stocks_left=len(data.delistings),
        days_without_a_trade=int((~pd.MultiIndex.from_frame(member).isin(traded)).sum()),
        large_moves_accepted=len(data.real_moves),
    )


def _commit(known: str) -> str:
    """The commit of the code, for the person who has to check it out again."""
    git = shutil.which("git")
    if known not in ("", "dev") or git is None:
        return known
    # The hash alone, with "-dirty" after it when something was not committed.
    command = [git, "-C", str(Path(__file__).parent), "describe", "--always", "--dirty"]
    command += ["--abbrev=40", "--exclude=*"]
    asked = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)  # noqa: S603 - a fixed command
    return asked.stdout.strip() or known


__all__ = ["DataFacts", "Run", "load_runs", "recorded_train", "reproduce_run", "unreadable_runs"]
