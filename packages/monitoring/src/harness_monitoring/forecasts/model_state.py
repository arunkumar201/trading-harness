"""Whether a model can still be trusted: healthy, watch or stop using.

One state for each model version, horizon, and real or sample data, judged on its newest results.
Every on-time forecast counts, also the ones that the ranking rejected: this judges the model, not
the ranking.

* **watch**: too few results to judge, or no better than the baseline.
* **healthy**: better than the baseline, and higher chances went with higher returns.
* **stop using**: worse than the baseline by more than chance explains.

The baseline always says the base rate of the same forecasts. "Stop using" stays until a person
calls ``allow_again``. After that only sessions that end later count, so that the results that the
person has already looked at can't stop the model again.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from statistics import fmean, stdev
from typing import Any

from ..calendar import TradingCalendar
from ..chain import canonical_json
from ..clock import Clock, from_us, to_us
from ..db import Database
from ..notify.outbox import Outbox
from ..ops.audit import AuditLog
from .scorecard import DEFAULT_MIN_SAMPLE, Pair, ScorecardFilter, ScorecardService, summarise

WINDOW_PERIODS = 20
"""How far back the newest results go, in horizons: 20 target days for 1 session, 100 for 5."""
MIN_PERIODS = 10
_ACTOR = "model-watch"
_SURE = 2.0
"""Standard errors that the loss must be worse by. One look is wrong about 1 time in 40, and
there is a look every day, so a weak but honest model is sometimes stopped. A person can undo that;
money lost on a broken model can't be undone."""
_MEASURES = {
    "n",
    "n_target_days",
    "base_rate",
    "brier_score",
    "brier_skill",
    "calibration_error",
    "rank_correlation",
}


class ModelState(StrEnum):
    HEALTHY = "healthy"
    WATCH = "watch"
    STOP_USING = "stop_using"


class UnknownModelError(LookupError):
    """No state is saved for this model and horizon."""


class ModelNotStoppedError(ValueError):
    """Only a stopped model can be allowed again."""


@dataclass(frozen=True, slots=True)
class ModelKey:
    model_version: str
    horizon_sessions: int
    is_sample: bool = False


@dataclass(frozen=True, slots=True)
class Judgement:
    state: ModelState
    reason: str
    measures: dict[str, Any]


@dataclass(frozen=True, slots=True)
class StateChange:
    seq: int
    key: ModelKey
    state: ModelState
    at: datetime
    actor: str
    reason: str
    measures: dict[str, Any]
    """The numbers it was based on, from that day. Without scores when a person changed it."""


def judge(
    pairs: Sequence[Pair], horizon_sessions: int, *, min_sample: int = DEFAULT_MIN_SAMPLE
) -> Judgement:
    """Judge one model on its newest results. Forecasts without a fair result are left out."""
    by_day: defaultdict[date, list[Pair]] = defaultdict(list)
    for pair in pairs:
        if not pair.stored.late and pair.outcome is not None and pair.outcome.measurement:
            by_day[pair.stored.target_day].append(pair)
    days = [by_day[day] for day in sorted(by_day)[-WINDOW_PERIODS * horizon_sessions :]]
    score = summarise([pair for day in days for pair in day], min_sample=min_sample)
    measures = score.model_dump(mode="json", include=_MEASURES) | {"enough_data": True}
    need_days = MIN_PERIODS * horizon_sessions
    if score.base_rate is None or not score.enough_data or len(days) < need_days:
        return Judgement(
            ModelState.WATCH,
            f"Too few results to judge. It needs {min_sample} forecasts over {need_days} days.",
            measures | {"enough_data": False},
        )
    if _surely_worse([_excess_loss(day, score.base_rate) for day in days], horizon_sessions):
        return Judgement(
            ModelState.STOP_USING,
            f"Its chances were worse than always saying {score.base_rate:.0%}, over"
            f" {score.n} forecasts and {len(days)} days (Brier score {score.brier_score:.3f}).",
            measures,
        )
    if (score.brier_skill or 0) <= 0 or (score.rank_correlation or 0) <= 0:
        return Judgement(
            ModelState.WATCH,
            f"No better than the baseline over {score.n} forecasts and {len(days)} days.",
            measures,
        )
    return Judgement(
        ModelState.HEALTHY,
        f"Better than the baseline over {score.n} forecasts and {len(days)} days.",
        measures,
    )


class ModelWatch:
    """Keeps the states. ``scorecards``, ``audit`` and ``outbox`` must use the same ``Database``."""

    def __init__(
        self,
        db: Database,
        scorecards: ScorecardService,
        calendar: TradingCalendar,
        clock: Clock,
        audit: AuditLog,
        outbox: Outbox,
        *,
        channels: Sequence[str],
        min_sample: int = DEFAULT_MIN_SAMPLE,
    ) -> None:
        self._db = db
        self._scorecards = scorecards
        self._calendar = calendar
        self._clock = clock
        self._audit = audit
        self._outbox = outbox
        self._channels = tuple(channels)
        self._min_sample = min_sample

    def refresh(self) -> tuple[StateChange, ...]:
        """Judge every model on the saved results, and return what changed.

        A stopped model is left alone. Running it again on the same results changes nothing.
        """
        # shortcut: reads the whole record; load only the window once that takes seconds.
        groups: defaultdict[ModelKey, list[Pair]] = defaultdict(list)
        for is_sample in (False, True):
            for pair in self._scorecards.pairs(ScorecardFilter(is_sample=is_sample)):
                forecast = pair.stored.forecast
                key = ModelKey(forecast.model_version, forecast.horizon_sessions, is_sample)
                groups[key].append(pair)
        changes = []
        for key, pairs in groups.items():
            current = self.get(key)
            if current is not None and current.state is ModelState.STOP_USING:
                continue
            allowed = self._allowed_on(key)
            fresh = [p for p in pairs if allowed is None or p.stored.target_day > allowed]
            found = judge(fresh, key.horizon_sessions, min_sample=self._min_sample)
            if current is not None and _same(current, found):
                continue
            with self._db.transaction(durable=True):
                if self.get(key) != current:
                    continue  # Changed while this was judging. The next run looks again.
                change = self._save(key, found, _ACTOR)
                if change.state is ModelState.STOP_USING:
                    self._warn(change)
            changes.append(change)
        return tuple(changes)

    def allow_again(self, key: ModelKey, *, person: str, reason: str) -> StateChange:
        """Undo "stop using". A person's decision: never call it from a job or an AI tool.

        The model goes to watch, and is judged again on sessions that end after today.
        """
        if person.strip() in ("", _ACTOR) or not reason.strip():
            raise ValueError("say who allows the model again, and why")
        with self._db.transaction(durable=True):
            current = self.get(key)
            if current is None:
                raise UnknownModelError(f"no state for {key.model_version}")
            if current.state is not ModelState.STOP_USING:
                raise ModelNotStoppedError(f"{key.model_version} is not stopped")
            allowed = Judgement(ModelState.WATCH, reason.strip(), {"enough_data": False})
            return self._save(key, allowed, person.strip())

    def get(self, key: ModelKey) -> StateChange | None:
        """The state now, or None when the model has no forecast on record."""
        history = self.history(key, limit=1)
        return history[0] if history else None

    def may_use(self, key: ModelKey) -> bool:
        """False only while the model is stopped. For the code that picks a model."""
        current = self.get(key)
        return current is None or current.state is not ModelState.STOP_USING

    def history(self, key: ModelKey, *, limit: int = 100) -> tuple[StateChange, ...]:
        """Newest first."""
        rows = self._db.all(
            "SELECT * FROM model_states WHERE model_version=? AND horizon_sessions=?"
            " AND is_sample=? ORDER BY seq DESC LIMIT ?",
            (key.model_version, key.horizon_sessions, int(key.is_sample), limit),
        )
        return tuple(_from_row(row) for row in rows)

    def list(self) -> tuple[StateChange, ...]:
        """The state of every model now, the newest change first."""
        rows = self._db.all(
            "SELECT * FROM model_states WHERE seq IN (SELECT MAX(seq) FROM model_states"
            " GROUP BY model_version, horizon_sessions, is_sample) ORDER BY seq DESC"
        )
        return tuple(_from_row(row) for row in rows)

    def _allowed_on(self, key: ModelKey) -> date | None:
        """The day a person last undid a stop."""
        row = self._db.one(
            "SELECT MAX(at_us) AS at_us FROM model_states WHERE model_version=?"
            " AND horizon_sessions=? AND is_sample=? AND actor<>?",
            (key.model_version, key.horizon_sessions, int(key.is_sample), _ACTOR),
        )
        if row is None or row["at_us"] is None:
            return None
        return self._calendar.local_date(from_us(row["at_us"]))

    def _save(self, key: ModelKey, found: Judgement, actor: str) -> StateChange:
        self._db.execute(
            "INSERT INTO model_states(model_version,horizon_sessions,is_sample,state,at_us,actor,"
            "reason,measures) VALUES (?,?,?,?,?,?,?,?)",
            (
                key.model_version,
                key.horizon_sessions,
                int(key.is_sample),
                found.state.value,
                to_us(self._clock.now()),
                actor,
                found.reason,
                canonical_json(found.measures),
            ),
        )
        self._audit.record(
            actor,
            f"model.{found.state.value}",
            key.model_version,
            {
                "horizon_sessions": key.horizon_sessions,
                "is_sample": key.is_sample,
                "reason": found.reason,
            },
        )
        saved = self.get(key)
        if saved is None:
            raise RuntimeError("the state was not saved")
        return saved

    def _warn(self, change: StateChange) -> None:
        if not self._channels:  # whoever runs the app decides on models, not this inbox
            return
        key = change.key
        self._outbox.enqueue(
            dedupe_key=f"model_state:{change.seq}",
            kind="model",
            title=f"Stop using model {key.model_version} for {key.horizon_sessions} sessions",
            body=f"{change.reason} It stays stopped until a person allows it again.",
            severity="warning",
            channels=self._channels,
            ref_id=key.model_version,
            is_sample=key.is_sample,
        )


def _same(current: StateChange, found: Judgement) -> bool:
    """Watch means two things, so going from too few results to no better is a change too."""
    return (
        current.state is found.state
        and current.measures["enough_data"] == found.measures["enough_data"]
    )


def _excess_loss(day: Sequence[Pair], base_rate: float) -> float:
    """How much worse than the baseline one target day was: the mean gap in squared error."""
    gaps = []
    for pair in day:
        if pair.outcome is not None and pair.outcome.measurement is not None:
            event = pair.outcome.measurement.event_happened
            probability = pair.stored.forecast.probability
            gaps.append((probability - event) ** 2 - (base_rate - event) ** 2)
    return fmean(gaps)


def _surely_worse(daily: Sequence[float], horizon_sessions: int) -> bool:
    """Whether the mean is above zero by more than chance explains.

    Forecasts for one day move together, so a day counts once. Forecasts over h sessions share
    h - 1 of them with the next day's, so h days count as one.
    """
    error = stdev(daily) / math.sqrt(len(daily) / horizon_sessions)
    return fmean(daily) > _SURE * error


def _from_row(row: sqlite3.Row) -> StateChange:
    return StateChange(
        seq=row["seq"],
        key=ModelKey(row["model_version"], row["horizon_sessions"], bool(row["is_sample"])),
        state=ModelState(row["state"]),
        at=from_us(row["at_us"]),
        actor=row["actor"],
        reason=row["reason"],
        measures=json.loads(row["measures"]),
    )
