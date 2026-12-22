from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from harness_prediction.store import ForecastConflictError, SqliteForecastStore, StoreSchemaError
from harness_prediction.types import DataKind, Forecast, ForecastSpec, ModelStatus

SPEC_5 = ForecastSpec(horizon=5, target=0.03, loss=0.03)
SPEC_20 = ForecastSpec(horizon=20, target=0.08, loss=0.06)
DAY = date(2026, 1, 5)
CREATED = datetime(2026, 1, 5, 12, tzinfo=UTC)


def make(
    instrument: str = "NSE:RELIANCE",
    as_of: date = DAY,
    model: str = "m1",
    spec: ForecastSpec = SPEC_5,
    **changes: Any,
) -> Forecast:
    values: dict[str, Any] = {
        "forecast_id": Forecast.make_id(model, instrument, as_of, spec),
        "instrument_id": instrument,
        "as_of_session": as_of,
        "created_at": CREATED,
        "is_backfill": False,
        "spec": spec,
        "expected_return": 0.1 + 0.2,
        "prob_positive": 0.6,
        "prob_target": 0.4,
        "prob_loss": 0.2,
        "round_trip_cost": 0.002,
        "reference_close": 2500.0,
        "median_turnover": 1e9,
        "daily_volatility": 0.015,
        "regime": "calm",
        "model_id": model,
        "model_status": ModelStatus.EXPERIMENTAL,
        "data_kind": DataKind.REAL,
        "data_fingerprint": "abc",
    }
    return Forecast(**(values | changes))


@pytest.fixture
def store(tmp_path: Path) -> Iterator[SqliteForecastStore]:
    with SqliteForecastStore(tmp_path / "nested" / "forecasts.db") as opened:
        yield opened


def test_saved_forecast_reads_back_unchanged(store: SqliteForecastStore) -> None:
    forecast = make()
    assert store.save([forecast]) == 1
    assert store.get(forecast.forecast_id) == forecast
    assert store.get("missing") is None
    assert store.save([]) == 0


def test_saving_again_is_a_no_op_that_keeps_the_first_record(store: SqliteForecastStore) -> None:
    first = make()
    rerun = make(
        created_at=CREATED + timedelta(days=9), is_backfill=True, model_status=ModelStatus.APPROVED
    )
    assert store.save([first, first]) == 1
    assert store.save([first, rerun]) == 0
    assert store.get(first.forecast_id) == first


@pytest.mark.parametrize(
    "change",
    [{"prob_positive": 0.61}, {"expected_return": 0.3}, {"data_fingerprint": "other"}],
)
def test_conflict_raises_and_saves_nothing(
    store: SqliteForecastStore, change: dict[str, Any]
) -> None:
    first = make()
    new = make("NSE:TCS")
    store.save([first])
    with pytest.raises(ForecastConflictError) as caught:
        store.save([new, make(**change)])
    assert caught.value.fields == tuple(change)
    assert store.get(first.forecast_id) == first
    assert store.get(new.forecast_id) is None


def test_non_finite_numbers_are_refused(store: SqliteForecastStore) -> None:
    with pytest.raises(ValueError, match="expected_return must be a finite number"):
        # model_copy skips validation, so the store checks again.
        store.save([make().model_copy(update={"expected_return": float("nan")})])


def test_rows_cannot_be_changed_by_other_clients(tmp_path: Path) -> None:
    path = tmp_path / "f.db"
    with SqliteForecastStore(path) as store:
        store.save([make()])
    conn = sqlite3.connect(path)
    for sql in ("UPDATE forecasts SET payload = ''", "DELETE FROM forecasts"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(sql)
    conn.close()


def test_latest_gives_newest_session_per_spec_and_model(store: SqliteForecastStore) -> None:
    newer = DAY + timedelta(days=1)
    store.save(
        [
            make(),
            make(as_of=newer),
            make(spec=SPEC_20),
            make(model="m2"),
            make("NSE:TCS", as_of=newer),
            make(as_of=newer, model="sample", data_kind=DataKind.SAMPLE),
        ]
    )
    assert store.latest("NSE:RELIANCE") == [
        make(as_of=newer),
        make(model="m2"),
        make(spec=SPEC_20),
    ]
    assert store.latest("NSE:RELIANCE", horizon=20) == [make(spec=SPEC_20)]
    assert store.latest("NSE:RELIANCE", model_id="m2") == [make(model="m2")]
    assert [f.model_id for f in store.latest("NSE:RELIANCE", data_kind=DataKind.SAMPLE)] == [
        "sample"
    ]
    assert store.latest("NSE:NONE") == []


def test_session_returns_one_model_and_prefers_approved(store: SqliteForecastStore) -> None:
    late = CREATED + timedelta(hours=1)
    old = make("NSE:TCS", model="old")
    new = make("NSE:TCS", model="new", created_at=late)
    store.save([old, make(model="new", created_at=late), new])
    assert store.session(DAY, 5) == [make(model="new", created_at=late), new]
    assert store.session(None, 5, "old") == [old]

    approved = make("NSE:TCS", model="good", model_status=ModelStatus.APPROVED)
    store.save([approved])
    assert store.session(DAY, 5) == [approved]


def test_session_none_is_newest_and_never_mixes_data_kinds(store: SqliteForecastStore) -> None:
    newer = DAY + timedelta(days=1)
    sample = make(as_of=newer, model="s", data_kind=DataKind.SAMPLE)
    store.save([make(), sample])
    assert store.session(None, 5) == [make()]
    assert store.session(None, 5, data_kind=DataKind.SAMPLE) == [sample]
    assert store.session(newer, 5) == []
    assert store.session(None, 20) == []


def test_history_is_newest_first_and_bounded(store: SqliteForecastStore) -> None:
    days = [DAY + timedelta(days=n) for n in range(5)]
    store.save([make(as_of=day) for day in days])
    store.save([make(as_of=days[4], model="s", data_kind=DataKind.SAMPLE)])
    found = store.history("NSE:RELIANCE", 5, 2)
    assert [f.as_of_session for f in found] == [days[4], days[3]]
    assert all(f.data_kind is DataKind.REAL for f in found)
    assert len(store.history("NSE:RELIANCE", 5, 100, since=days[3])) == 2
    with pytest.raises(ValueError, match="limit"):
        store.history("NSE:RELIANCE", 5, 0)


def test_input_is_never_treated_as_sql(store: SqliteForecastStore) -> None:
    store.save([make()])
    assert store.latest("' OR 1=1 --") == []
    assert store.session(None, 5, "m1' OR '1'='1") == []


def test_unknown_schema_is_refused(tmp_path: Path) -> None:
    newer, foreign = tmp_path / "newer.db", tmp_path / "foreign.db"
    for path, sql in ((newer, "PRAGMA user_version = 99"), (foreign, "CREATE TABLE x (y)")):
        conn = sqlite3.connect(path)
        conn.execute(sql)
        conn.commit()
        conn.close()
        with pytest.raises(StoreSchemaError):
            SqliteForecastStore(path)


def test_closed_store_refuses_work_and_leaves_no_wal(tmp_path: Path) -> None:
    store = SqliteForecastStore(tmp_path / "f.db")
    store.save([make()])
    store.close()
    store.close()
    with pytest.raises(RuntimeError, match="closed"):
        store.latest("NSE:RELIANCE")
    assert [path.name for path in tmp_path.iterdir()] == ["f.db"]


def test_concurrent_opening_writing_and_reading(tmp_path: Path) -> None:
    path = tmp_path / "f.db"
    names = [f"NSE:S{n}" for n in range(50)]

    def work(worker: int) -> int:
        """Half the batches overlap between workers, half are their own."""
        added = 0
        with SqliteForecastStore(path) as store:
            for step in range(4):
                day = DAY + timedelta(days=step)
                for model in ("shared", f"own{worker}"):
                    added += store.save([make(name, day, model) for name in names])
                    # A reader must see whole batches only.
                    assert len(store.session(day, 5, model)) == len(names)
        return added

    with ThreadPoolExecutor(12) as pool:
        added = sum(pool.map(work, range(12)))
    assert added == 4 * len(names) * (1 + 12)


def test_one_store_shared_by_many_threads(store: SqliteForecastStore) -> None:
    batches = [[make(f"NSE:S{n}", DAY + timedelta(days=d)) for n in range(30)] for d in range(20)]
    with ThreadPoolExecutor(16) as pool:
        assert sum(pool.map(store.save, batches * 3)) == 600
        assert all(
            len(rows) == 20
            for rows in pool.map(lambda n: store.history(f"NSE:S{n}", 5, 100), range(30))
        )


def test_reads_stay_fast_with_20k_forecasts(store: SqliteForecastStore) -> None:
    names = [f"NSE:S{n}" for n in range(250)]
    days = [DAY + timedelta(days=n) for n in range(40)]
    rows = [
        make(name, day, spec=spec) for day in days for spec in (SPEC_5, SPEC_20) for name in names
    ]
    assert store.save(rows) == 20_000

    reads: dict[str, Callable[[int], list[Forecast]]] = {
        "latest": lambda n: store.latest(names[n]),
        "session": lambda n: store.session(None, 5),
        "history": lambda n: store.history(names[n], 20, 250),
    }
    for label, read in reads.items():
        times = []
        for n in range(100):
            start = time.perf_counter()
            assert read(n)
            times.append((time.perf_counter() - start) * 1000)
        times.sort()
        print(f"{label}: p50 {times[50]:.2f} ms, p95 {times[95]:.2f} ms")
        assert times[95] < 50
