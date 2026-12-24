"""The model registry, and the record of every forecast. See migration 0010.

The files of a model stay in the artifact folder (``harness_prediction.registry``). The table says
which models there are and what each one is used for.

A forecast row is written once, before the result is known. It also holds the stocks that a limit
removed and those the model gave no forecast for, because a record of only the good ones proves
nothing.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any

import orjson
from harness.calendar import IST, SessionCalendar
from harness_market.session import CLOSE, OPEN
from harness_prediction import Forecast, ModelCard, ModelStatus, NoForecast
from harness_prediction.types import DataKind
from sqlalchemy import insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import GENESIS, Audit
from harness_api.db import ForecastRow, ModelRow, Sessions

# A job's key is "forecast:2026-12-21:<model>" and has 64 characters at most.
LONGEST_MODEL_ID = 44
_FORECAST_LOCK = 7_203_117
_HASHED = (
    "seq",
    "id",
    "instrument_id",
    "model_version",
    "decision",
    "made_at",
    "recorded_at",
    "base_day",
    "target_day",
    "late",
    "is_sample",
    "horizon",
    "input_hash",
    "stage",
    "reason",
    "payload",
)


class Stage(StrEnum):
    CANDIDATE = "candidate"  # trained, not used
    SHADOW = "shadow"  # makes forecasts to be compared with results, not to be shown as advice
    ACTIVE = "active"  # the one in use for its horizon
    RETIRED = "retired"  # never used again


SERVING = (Stage.SHADOW, Stage.ACTIVE)


class Decision(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"  # a forecast that a ranking limit removed
    NONE = "none"  # the model gave no forecast


class RegistryRefusal(ValueError):
    """The registry doesn't allow this. The message says why."""


class ResultKnown(ValueError):
    """The target session has closed, so this would not be a forecast."""


class Models:
    def __init__(self, sessions: Sessions, audit: Audit) -> None:
        self._sessions = sessions
        self._audit = audit

    async def add(self, card: ModelCard, artifact_hash: str, person: str) -> bool:
        """Register a trained model as a candidate. False when it is there already."""
        if len(card.model_id) > LONGEST_MODEL_ID:
            raise RegistryRefusal(f"A model id has at most {LONGEST_MODEL_ID} characters.")
        known = await self.get(card.model_id)
        if known is not None:
            if known.artifact_hash != artifact_hash:
                raise RegistryRefusal(f"{card.model_id} is registered with other files.")
            return False
        async with self._sessions.begin() as session:
            await self._audit.add(
                session,
                "model.added",
                after={"model": card.model_id, "artifact_hash": artifact_hash, "by": person},
            )
            session.add(
                ModelRow(
                    id=card.model_id,
                    artifact_hash=artifact_hash,
                    spec=card.spec.key,
                    horizon=card.spec.horizon,
                    is_sample=card.data_kind is not DataKind.REAL,
                    feature_version=card.feature_fingerprint,
                    data_version=card.data_fingerprint,
                    code_version=card.code_version,
                    train_start=card.train_start,
                    train_end=card.train_end,
                    scores=_scores(card),
                    card=card.model_dump(mode="json"),
                    approved=card.status is ModelStatus.APPROVED,
                    created_at=card.created_at,
                    stage=Stage.CANDIDATE,
                    stage_by=person,
                    stage_reason="Added",
                    stage_at=datetime.now(UTC),
                )
            )
        return True

    async def list(self, stages: Sequence[Stage] = tuple(Stage)) -> Sequence[ModelRow]:
        async with self._sessions() as session:
            found = select(ModelRow).where(ModelRow.stage.in_(stages))
            return (await session.scalars(found.order_by(ModelRow.created_at, ModelRow.id))).all()

    async def get(self, model_id: str) -> ModelRow | None:
        async with self._sessions() as session:
            return await session.get(ModelRow, model_id)

    async def card(self, model_id: str) -> dict[str, Any] | None:
        """What was saved of its training and its tests. None for a model from before 0021."""
        async with self._sessions() as session:
            found: dict[str, Any] | None = await session.scalar(
                select(ModelRow.card).where(ModelRow.id == model_id)
            )
            return found

    async def move(self, model_id: str, stage: Stage, *, person: str, reason: str) -> None:
        """A person changes what a model is used for. Only an approved model can be active.

        The model that was active for the same forecast is retired.
        """
        if not person.strip() or not reason.strip():
            raise RegistryRefusal("A change of stage needs the name of a person and a reason.")
        async with self._sessions.begin() as session:
            # The audit row comes first: it puts two people who do this at once in line.
            await self._audit.add(
                session,
                "model.stage",
                after={"model": model_id, "stage": stage, "by": person},
                reason=reason,
            )
            model = await session.get(ModelRow, model_id)
            if model is None:
                raise RegistryRefusal(f"No model {model_id} is registered.")
            if model.stage == Stage.RETIRED:
                raise RegistryRefusal(f"{model_id} is retired. Train a new model instead.")
            if stage is Stage.ACTIVE and not model.approved:
                raise RegistryRefusal(f"{model_id} has not passed every check of its test report.")
            changed = {"stage_by": person, "stage_at": datetime.now(UTC)}
            if stage is Stage.ACTIVE:
                replaced = await session.scalars(
                    update(ModelRow)
                    .where(
                        ModelRow.stage == Stage.ACTIVE,
                        ModelRow.spec == model.spec,
                        ModelRow.is_sample == model.is_sample,
                        ModelRow.id != model_id,
                    )
                    .values(stage=Stage.RETIRED, stage_reason=f"Replaced by {model_id}", **changed)
                    .returning(ModelRow.id)
                )
                for old in replaced.all():
                    await self._audit.add(
                        session,
                        "model.stage",
                        after={"model": old, "stage": Stage.RETIRED, "by": person},
                        reason=f"Replaced by {model_id}",
                    )
            await session.execute(
                update(ModelRow)
                .where(ModelRow.id == model_id)
                .values(stage=stage, stage_reason=reason, **changed)
            )


def _scores(card: ModelCard) -> dict[str, Any]:
    """The results in short. The card in the artifact folder has the whole report."""
    bearish = card.report.get("portfolio", {}).get("bearish_lag_universe", {}).get("low")
    return {
        "test_sessions": card.report.get("test_sessions"),
        "comparison": card.report.get("comparison"),
        "bearish_tested": bearish is not None and bearish > 0,
        "checks": len(card.checks),
        "features": card.settings.get("features", "core"),
        "instruments": card.instruments,
        "failed_checks": [check.name for check in card.checks if not check.passed],
    }


@dataclass(frozen=True, slots=True)
class Judged:
    """What the model said about one stock, and what became of it."""

    said: Forecast | NoForecast
    reason: str | None = None
    """The limit that removed a forecast."""

    @property
    def decision(self) -> Decision:
        if isinstance(self.said, NoForecast):
            return Decision.NONE
        return Decision.REJECTED if self.reason else Decision.ACCEPTED


class ForecastRecord:
    """Rows are only added, each with the hash of the row before it."""

    def __init__(
        self,
        sessions: Sessions,
        calendar: SessionCalendar,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._calendar = calendar
        self._clock = clock

    async def save(self, judged: Sequence[Judged], stage: Stage) -> int:
        """Save what one model said about one session: all of it or nothing.

        Returns how many rows are new: 0 when this model and session were saved before, because the
        first answer stands. Raises ``ResultKnown`` once the target session has closed.
        """
        if not judged:
            return 0
        model_id, day, spec = _one_run(judged)
        target = day
        for _ in range(spec.horizon):
            target = self._calendar.next_session(target)
        opens = next_open(self._calendar, day)
        async with self._sessions.begin() as session:
            await _wait_in_line(session)
            if await _saved(session, model_id, day):
                return 0
            # Read here: waiting for the others may have passed the close.
            now = self._clock()
            if now >= datetime.combine(target, CLOSE, IST):
                raise ResultKnown(f"The target session {target} has closed.")
            last = (
                await session.execute(
                    select(ForecastRow.seq, ForecastRow.hash)
                    .order_by(ForecastRow.seq.desc())
                    .limit(1)
                )
            ).one_or_none()
            seq, previous = (0, GENESIS) if last is None else (last.seq, last.hash)
            rows = []
            for item in judged:
                said, seq = item.said, seq + 1
                row: dict[str, Any] = {
                    "seq": seq,
                    "id": said.forecast_id,
                    "instrument_id": said.instrument_id,
                    "model_version": model_id,
                    "decision": item.decision,
                    "made_at": said.created_at,
                    "recorded_at": now,
                    "base_day": day,
                    "target_day": target,
                    # Part of the move could be seen already.
                    "late": now >= opens or (isinstance(said, Forecast) and said.is_backfill),
                    "is_sample": said.data_kind is not DataKind.REAL,
                    "horizon": spec.horizon,
                    "input_hash": said.data_fingerprint,
                    "stage": stage,
                    "reason": said.reason if isinstance(said, NoForecast) else item.reason,
                    "payload": said.model_dump_json(),
                }
                digest = _hash(previous, row)
                rows.append({**row, "previous_hash": previous, "hash": digest})
                previous = digest
            await session.execute(insert(ForecastRow), rows)
        return len(rows)

    async def has(self, model_id: str, day: date) -> bool:
        async with self._sessions() as session:
            return await _saved(session, model_id, day)

    async def get(self, forecast_id: str) -> Forecast | NoForecast | None:
        async with self._sessions() as session:
            row = await session.scalar(select(ForecastRow).where(ForecastRow.id == forecast_id))
        if row is None:
            return None
        kind = NoForecast if row.decision == Decision.NONE else Forecast
        return kind.model_validate_json(row.payload)

    async def first_broken(self) -> int | None:
        """The number of the first row that was changed, removed or added by hand."""
        previous, count = GENESIS, 0
        async with self._sessions() as session:
            async for row in await session.stream_scalars(
                select(ForecastRow).order_by(ForecastRow.seq).execution_options(yield_per=1000)
            ):
                count += 1
                values = {name: getattr(row, name) for name in _HASHED}
                if (row.seq, row.previous_hash, row.hash) != (
                    count,
                    previous,
                    _hash(previous, values),
                ):
                    return count
                previous = row.hash
        return None


def _one_run(judged: Sequence[Judged]) -> tuple[str, date, Any]:
    first = judged[0].said
    run = (first.model_id, first.as_of_session, first.spec)
    if any((i.said.model_id, i.said.as_of_session, i.said.spec) != run for i in judged):
        raise ValueError("Save the forecasts of one model and one session at a time.")
    return run


async def _wait_in_line(session: AsyncSession) -> None:
    """One writer at a time, until this transaction ends, because each row needs the one before."""
    if session.get_bind().dialect.name == "postgresql":
        await session.execute(text(f"SELECT pg_advisory_xact_lock({_FORECAST_LOCK})"))
    else:
        await session.execute(text("BEGIN IMMEDIATE"))


async def _saved(session: AsyncSession, model_id: str, day: date) -> bool:
    found = select(ForecastRow.seq).where(
        ForecastRow.model_version == model_id, ForecastRow.base_day == day
    )
    return await session.scalar(found.limit(1)) is not None


def _hash(previous: str, row: dict[str, Any]) -> str:
    fields = [_plain(row[name]) for name in _HASHED]
    return hashlib.sha256(previous.encode() + orjson.dumps(fields)).hexdigest()


def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="microseconds")
    return value.isoformat() if isinstance(value, date) else value


def next_open(calendar: SessionCalendar, day: date) -> datetime:
    """When the session after ``day`` opens. From then on a forecast from ``day`` is late."""
    return datetime.combine(calendar.next_session(day), OPEN, IST)
