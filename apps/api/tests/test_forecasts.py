"""The model registry, the forecast record and the nightly job, on SQLite and on PostgreSQL.

uv run --all-packages pytest apps/api -k forecast -m integration

The days are in 2035, because the database compares each target day with its own clock.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from api_support import make_provider
from harness.calendar import IST, sample_calendar
from harness_api.audit import Audit, verify
from harness_api.db import create_engine, create_sessions
from harness_api.forecasts import (
    Decision,
    ForecastRecord,
    Judged,
    Models,
    RegistryRefusal,
    ResultKnown,
    Stage,
)
from harness_api.worker import models as models_command
from harness_api.worker.jobs.forecast import NightlyForecasts, Prices, provider_prices
from harness_api.worker.queue import Job, JobQueue, JobStatus
from harness_api.worker.runner import JobRunner
from harness_api.worker.scheduler import Scheduler
from harness_prediction import (
    FileModelRegistry,
    Forecast,
    ForecastSpec,
    MarketData,
    ModelCard,
    ModelStatus,
    TrainSettings,
    train,
)
from harness_prediction.models import LightGbmSettings
from harness_prediction.sample import sample_market
from harness_prediction.types import DataKind, ReleaseCheck
from job_support import MakeQueue, ended, until
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

CALENDAR = sample_calendar()  # these tests use sample prices
SPEC = ForecastSpec(horizon=5, target=0.03, loss=0.03)
FAST = TrainSettings(
    min_train_sessions=150,
    test_sessions=60,
    calibration_blocks=2,
    lightgbm=LightGbmSettings(trees=20, min_data_in_leaf=100, learning_rate=0.08),
    bootstrap_rounds=100,
)
QUIET = "NSE:SAMPLE001"


@dataclass
class Market:
    folder: Path
    model_id: str
    data: MarketData
    day: date


@pytest.fixture(scope="module")
def market(tmp_path_factory: pytest.TempPathFactory) -> Market:
    folder = tmp_path_factory.mktemp("forecasts")
    made = sample_market(stocks=30, sessions=330, signal=0.3, start=date(2034, 1, 2))
    day = made.sessions[-1]
    # One stock did not trade on the last day, so the model has no forecast for it.
    quiet = (made.bars["instrument_id"] == QUIET) & (made.bars["session"] == day)
    data = MarketData(
        bars=made.bars[~quiet],
        members=made.members,
        delistings=made.delistings,
        kind=made.kind,
        source=made.source,
        point_in_time_universe=made.point_in_time_universe,
        calendar=pd.bdate_range(made.sessions[0], periods=340),
    )
    # Trained without the last weeks, as a model is that has been in use for a while.
    until_then = data.truncated(data.sessions[-20].date())
    card = train(until_then, SPEC, FAST, FileModelRegistry(folder / "models"), threads=2)
    return Market(folder, card.model_id, data, day.date())


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@dataclass
class World:
    """One database, with everything that works on it."""

    queue: JobQueue
    models: Models
    record: ForecastRecord
    clock: Clock
    jobs: NightlyForecasts
    market: Market
    url: str
    prices_there: list[bool] = field(default_factory=lambda: [True])

    async def sql(self, statement: str) -> list[tuple[object, ...]]:
        engine = create_engine(self.url)
        try:
            async with engine.begin() as connection:
                found = await connection.execute(text(statement))
                return [tuple(row) for row in found] if found.returns_rows else []
        finally:
            await engine.dispose()

    @asynccontextmanager
    async def working(self) -> AsyncIterator[None]:
        stop = asyncio.Event()
        runner = JobRunner(self.queue, self.jobs.functions(), poll_seconds=0.05)
        task = asyncio.create_task(runner.work(stop))
        try:
            yield
        finally:
            stop.set()
            await task

    async def night(self) -> Job:
        """The evening of the last session, up to the end of the model's job."""
        await Scheduler(self.queue, [self.jobs.plan], clock=self.clock).look()
        async with self.working():
            assert (await ended(self.queue, f"forecast_day:{self.market.day}")).status == "done"
            return await ended(self.queue, f"forecast:{self.market.day}:{self.market.model_id}")


@pytest.fixture
async def world(jobs_url: str, make_queue: MakeQueue, market: Market) -> AsyncIterator[World]:
    engine = create_engine(jobs_url)
    sessions = create_sessions(engine)
    clock = Clock(datetime.combine(market.day, datetime.min.time(), IST) + timedelta(hours=19))
    there = [True]
    prices = Prices(CALENDAR, lambda day: market.data if there[0] else None)
    audit, queue = Audit("test"), make_queue(clock=clock)
    jobs = NightlyForecasts(queue, sessions, audit, market.folder, prices, clock=clock)
    models = Models(sessions, audit)
    record = ForecastRecord(sessions, CALENDAR, clock=clock)
    yield World(queue, models, record, clock, jobs, market, jobs_url, there)
    await engine.dispose()


async def in_use(world: World, stage: Stage = Stage.SHADOW) -> None:
    files = FileModelRegistry(world.market.folder / "models")
    model_id = world.market.model_id
    await world.models.add(files.card(model_id), files.digest(model_id), "Asha")
    await world.models.move(model_id, stage, person="Asha", reason="Compare it for a month")


def approved(card: ModelCard, model_id: str) -> ModelCard:
    """A card that says real data and all checks passed. The app has none."""
    return card.model_copy(
        update={
            "model_id": model_id,
            "status": ModelStatus.APPROVED,
            "data_kind": DataKind.REAL,
            "checks": (ReleaseCheck(name="all", passed=True, detail=""),),
        }
    )


def a_forecast(day: date, model_id: str = "m1", stock: str = "NSE:ZELQORA") -> Forecast:
    return Forecast(
        forecast_id=Forecast.make_id(model_id, stock, day, SPEC),
        instrument_id=stock,
        as_of_session=day,
        created_at=datetime.combine(day, datetime.min.time(), IST) + timedelta(hours=19),
        is_backfill=False,
        spec=SPEC,
        expected_return=0.01,
        prob_positive=0.1 + 0.2,
        prob_target=0.4,
        prob_loss=0.2,
        round_trip_cost=0.002,
        reference_close=100.0,
        median_turnover=1e9,
        daily_volatility=0.015,
        regime="up_calm",
        model_id=model_id,
        model_status=ModelStatus.EXPERIMENTAL,
        data_kind=DataKind.SAMPLE,
        data_fingerprint="0" * 64,
    )


async def test_one_night_saves_every_stock_once(world: World) -> None:
    await in_use(world)
    job = await world.night()
    assert job.status is JobStatus.DONE, job.error
    rows = await world.sql(
        "SELECT instrument_id, decision, reason, late, horizon, input_hash, target_day, "
        "stage, is_sample FROM forecasts ORDER BY seq"
    )
    members = world.market.data.members_on(pd.Timestamp(world.market.day))
    assert sorted(str(row[0]) for row in rows) == list(members)
    assert job.progress["saved"] == len(rows)
    # The ones that a limit removed, and those without a forecast, are there with the reason.
    by_decision = {name: [r for r in rows if r[1] == name] for name in Decision}
    assert by_decision[Decision.REJECTED]
    assert all(r[2] for r in rows if r[1] != Decision.ACCEPTED)
    assert not any(r[2] for r in by_decision[Decision.ACCEPTED])
    assert (QUIET, f"no trade on {world.market.day}") in {
        (r[0], r[2]) for r in by_decision[Decision.NONE]
    }
    target = CALENDAR.next_session(world.market.day)
    for _ in range(4):
        target = CALENDAR.next_session(target)
    assert {(bool(r[3]), r[4], str(r[6]), r[7], bool(r[8])) for r in rows} == {
        (False, 5, str(target), "shadow", True)
    }
    assert len({r[5] for r in rows}) == 1
    assert await world.record.first_broken() is None

    # The same job again, as after a worker that died before it could say that it was done.
    await world.sql("UPDATE jobs SET status = 'queued', progress = '{}'")
    assert (await world.night()).status is JobStatus.DONE
    assert await world.sql("SELECT count(*) FROM forecasts") == [(len(rows),)]


async def test_rebuild_gives_the_stored_probability(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    await in_use(world)
    await world.night()
    monkeypatch.setenv("DATABASE_URL", world.url)
    monkeypatch.setenv("FORECAST_DIR", str(world.market.folder))
    # Two rows with a number, and one of a stock without a forecast.
    for decision, count in (("rejected", 2), ("none", 1)):
        for forecast_id, payload in await world.sql(
            f"SELECT id, payload FROM forecasts WHERE decision = '{decision}' "  # noqa: S608
            f"ORDER BY seq LIMIT {count}"
        ):
            command = ["rebuild", str(forecast_id)]
            assert await asyncio.to_thread(models_command.main, command) == 0
            said, stored = capsys.readouterr().out, json.loads(str(payload))
            if decision == "rejected":
                assert f"chance of a gain {stored['prob_positive']!r}" in said
            else:
                assert stored["reason"] in said
    assert await asyncio.to_thread(models_command.main, ["rebuild", "fc_unknown"]) == 1
    assert "No forecast has the id fc_unknown" in capsys.readouterr().out


async def test_two_workers_save_one_set(world: World, make_queue: MakeQueue) -> None:
    day = world.market.day
    items = [Judged(a_forecast(day, stock=f"NSE:S{n}")) for n in range(20)]
    other = [Judged(a_forecast(day, "m2", f"NSE:S{n}"), "low_liquidity") for n in range(20)]
    saved = await asyncio.gather(
        *(world.record.save(rows, Stage.SHADOW) for rows in (items, other, items, other))
    )
    assert sorted(saved) == [0, 0, 20, 20]
    assert await world.sql("SELECT max(seq), count(*) FROM forecasts") == [(40, 40)]
    assert await world.record.first_broken() is None


async def test_a_forecast_never_changes(world: World) -> None:
    day = world.market.day
    first = a_forecast(day)
    assert await world.record.save([Judged(first)], Stage.SHADOW) == 1
    # A later run says something else. The first answer stands, to the last digit.
    again = first.model_copy(update={"prob_positive": 0.9})
    assert await world.record.save([Judged(again)], Stage.SHADOW) == 0
    assert await world.record.get(first.forecast_id) == first
    for change in ("UPDATE forecasts SET payload = ''", "DELETE FROM forecasts"):
        with pytest.raises(DBAPIError, match="append-only"):
            await world.sql(change)


async def test_no_forecast_for_a_past_target(world: World) -> None:
    day = world.market.day
    target = day
    for _ in range(5):
        target = CALENDAR.next_session(target)
    close = datetime.combine(target, datetime.min.time(), IST) + timedelta(hours=15, minutes=30)
    world.clock.now = close
    with pytest.raises(ResultKnown, match=f"target session {target} has closed"):
        await world.record.save([Judged(a_forecast(day))], Stage.SHADOW)
    world.clock.now = close - timedelta(seconds=1)
    assert await world.record.save([Judged(a_forecast(day))], Stage.SHADOW) == 1
    assert [bool(late) for (late,) in await world.sql("SELECT late FROM forecasts")] == [True]


async def test_the_database_refuses_a_past_target_too(world: World) -> None:
    """Whatever the clock of the process says."""
    past = date(2026, 1, 5)
    world.clock.now = datetime(2026, 1, 5, 14, tzinfo=UTC)
    with pytest.raises(DBAPIError, match="has closed"):
        await world.record.save([Judged(a_forecast(past))], Stage.SHADOW)
    assert await world.sql("SELECT count(*) FROM forecasts") == [(0,)]


async def test_a_change_behind_the_apps_back_is_found(world: World) -> None:
    day = world.market.day
    items = [Judged(a_forecast(day, stock=f"NSE:S{n}")) for n in range(3)]
    await world.record.save(items, Stage.SHADOW)
    if world.url.startswith("sqlite"):
        await world.sql("DROP TRIGGER forecasts_no_update")
    else:
        await world.sql("ALTER TABLE forecasts DISABLE TRIGGER forecasts_append_only")
    await world.sql("UPDATE forecasts SET decision = 'rejected' WHERE seq = 2")
    assert await world.record.first_broken() == 2


async def test_nothing_is_made_up_after_the_next_open(world: World) -> None:
    await in_use(world)
    await Scheduler(world.queue, [world.jobs.plan], clock=world.clock).look()
    opens = CALENDAR.next_session(world.market.day)
    world.clock.now = datetime.combine(opens, datetime.min.time(), IST) + timedelta(
        hours=9, minutes=15
    )
    async with world.working():
        job = await ended(world.queue, f"forecast:{world.market.day}:{world.market.model_id}")
    assert job.progress == {"skipped": "The next session has opened."}
    assert await world.sql("SELECT count(*) FROM forecasts") == [(0,)]


async def test_it_waits_for_the_prices(world: World) -> None:
    await in_use(world)
    world.prices_there[0] = False
    await Scheduler(world.queue, [world.jobs.plan], clock=world.clock).look()
    key = f"forecast:{world.market.day}:{world.market.model_id}"

    async def waits() -> bool:
        job = await world.queue.get(key)
        return job is not None and job.status is JobStatus.QUEUED and job.error is not None

    async with world.working():
        await until(waits)
        world.prices_there[0] = True
        world.clock.now += timedelta(minutes=16)
        job = await ended(world.queue, key)
    assert (job.status, job.attempts) == (JobStatus.DONE, 1)
    assert job.progress["saved"] > 0


async def test_only_models_in_use_make_forecasts(world: World) -> None:
    files = FileModelRegistry(world.market.folder / "models")
    model_id = world.market.model_id
    card, digest = files.card(model_id), files.digest(model_id)
    assert await world.models.add(card, digest, "Asha")
    assert not await world.models.add(card, digest, "Asha")
    low = card.report["portfolio"]["bearish_lag_universe"]["low"]
    row = await world.models.get(model_id)
    assert row is not None and row.scores["bearish_tested"] is (low is not None and low > 0)
    with pytest.raises(RegistryRefusal, match="other files"):
        await world.models.add(card, "0" * 64, "Asha")
    await Scheduler(world.queue, [world.jobs.plan], clock=world.clock).look()
    async with world.working():
        job = await ended(world.queue, f"forecast_day:{world.market.day}")
    assert job.progress == {"models": 0}


async def test_changed_model_files_are_refused(world: World) -> None:
    files = FileModelRegistry(world.market.folder / "models")
    model_id = world.market.model_id
    await world.models.add(files.card(model_id), "0" * 64, "Asha")
    await world.models.move(model_id, Stage.SHADOW, person="Asha", reason="Try it")
    data = world.market.data
    with pytest.raises(ValueError, match="not the ones that were registered"):
        world.jobs._judge(data, world.market.day, model_id, "0" * 64)


async def test_active_needs_the_promotion_rule_and_a_person(world: World) -> None:
    files = FileModelRegistry(world.market.folder / "models")
    card, models = files.card(world.market.model_id), world.models
    await models.add(card, "1" * 64, "Asha")
    with pytest.raises(RegistryRefusal, match="has not passed every check"):
        await models.move(card.model_id, Stage.ACTIVE, person="Asha", reason="It looks good")
    # Nor by a statement that goes round the code.
    with pytest.raises(DBAPIError, match="ck_models_active_is_approved"):
        await world.sql("UPDATE models SET stage = 'active'")
    for name in ("good-1", "good-2"):
        await models.add(approved(card, name), "2" * 64, "Asha")
        for person, reason in ((" ", "Passed"), ("Asha", " ")):
            with pytest.raises(RegistryRefusal, match="name of a person and a reason"):
                await models.move(name, Stage.ACTIVE, person=person, reason=reason)
    await asyncio.gather(
        *(
            models.move(name, Stage.ACTIVE, person="Asha", reason="Passed")
            for name in ("good-1", "good-2")
        )
    )
    stages = {m.id: m.stage for m in await models.list()}
    assert stages.pop(card.model_id) == Stage.CANDIDATE
    assert sorted(stages.values()) == [Stage.ACTIVE, Stage.RETIRED]
    (old,) = await models.list([Stage.RETIRED])
    assert old.stage_reason.startswith("Replaced by good-")
    with pytest.raises(RegistryRefusal, match="is retired"):
        await models.move(old.id, Stage.SHADOW, person="Asha", reason="Again")
    with pytest.raises(RegistryRefusal, match="No model unknown"):
        await models.move("unknown", Stage.SHADOW, person="Asha", reason="Try")
    with pytest.raises(RegistryRefusal, match="at most 44"):
        await models.add(approved(card, "x" * 45), "2" * 64, "Asha")
    engine = create_engine(world.url)
    audited = await world.sql(
        "SELECT count(*) FROM audit_log WHERE action IN ('model.added', 'model.stage')"
    )
    check = await verify(create_sessions(engine))
    await engine.dispose()
    assert (audited, check.ok) == ([(6,)], True)


async def test_the_command_registers_a_model(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", world.url)
    monkeypatch.setenv("FORECAST_DIR", str(world.market.folder))
    model_id = world.market.model_id

    async def command(*arguments: str) -> tuple[int, str]:
        code = await asyncio.to_thread(models_command.main, arguments)
        return code, capsys.readouterr().out.strip()

    assert await command("list") == (0, "No model is registered.")
    assert await command("add", model_id, "--by", "Asha") == (0, f"{model_id} is a candidate now.")
    move = ("move", model_id, "--by", "Asha", "--reason", "Try it")
    code, said = await command(*move, "active")
    assert (code, "has not passed every check" in said) == (1, True)
    assert await command(*move, "shadow") == (0, f"{model_id} is shadow now.")
    code, said = await command("list")
    assert said.startswith(f"{model_id}  shadow  experimental  sample data")
    assert said.endswith("by Asha: Try it")
    code, said = await command("add", "unknown", "--by", "Asha")
    assert (code, said) == (1, "no model named unknown")


def test_the_apps_own_prices_fit_the_model() -> None:
    provider = make_provider()
    prices = provider_prices(provider)
    day = provider.last_session()
    data = prices.until(day)
    assert data is not None
    assert data.kind is DataKind.SAMPLE
    assert data.sessions[-1].date() == day
    assert data.next_session(day) == prices.calendar.next_session(day)
    assert len(data.members) == len(provider.instruments())
    assert prices.until(prices.calendar.next_session(day)) is None


@pytest.fixture(autouse=True)
def _no_leftovers(market: Market) -> Iterator[None]:
    """Nothing half written stays in the folder."""
    yield
    assert not list(market.folder.rglob(".tmp-*"))
