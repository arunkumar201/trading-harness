"""Append-only storage for forecasts.

A forecast is only useful as evidence if nobody can change it after the fact, so rows are never
updated or deleted. Database triggers enforce this for every client of the file.
"""

from __future__ import annotations

import math
import sqlite3
import threading
import time
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Final, Protocol, Self

from harness_prediction.types import DataKind, Forecast, ModelStatus, utc

STORE_SCHEMA_VERSION: Final = 1

_BUSY_TIMEOUT_MS: Final = 10_000
_MAX_IDLE_CONNECTIONS: Final = 8

# A rerun may differ in these fields without contradicting the saved forecast.
_NOT_COMPARED: Final = {"created_at", "is_backfill", "model_status"}

_SCHEMA: Final = (
    """
    CREATE TABLE forecasts (
        forecast_id   TEXT PRIMARY KEY,
        instrument_id TEXT NOT NULL,
        as_of_session TEXT NOT NULL,
        horizon       INTEGER NOT NULL,
        spec_key      TEXT NOT NULL,
        model_id      TEXT NOT NULL,
        approved      INTEGER NOT NULL,
        data_kind     TEXT NOT NULL,
        created_at    TEXT NOT NULL,
        payload       TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX forecasts_by_session ON forecasts
        (data_kind, horizon, as_of_session, model_id, approved, created_at)
    """,
    """
    CREATE INDEX forecasts_by_model_session ON forecasts
        (data_kind, horizon, model_id, as_of_session)
    """,
    """
    CREATE INDEX forecasts_by_instrument ON forecasts
        (data_kind, instrument_id, horizon, as_of_session, created_at)
    """,
    """
    CREATE INDEX forecasts_latest ON forecasts
        (data_kind, instrument_id, spec_key, model_id, as_of_session)
    """,
    """
    CREATE TRIGGER forecasts_no_update BEFORE UPDATE ON forecasts
    BEGIN SELECT RAISE(ABORT, 'forecasts are append-only'); END
    """,
    """
    CREATE TRIGGER forecasts_no_delete BEFORE DELETE ON forecasts
    BEGIN SELECT RAISE(ABORT, 'forecasts are append-only'); END
    """,
)


class ForecastConflictError(ValueError):
    """A saved forecast would have been contradicted by a new one with the same id."""

    def __init__(self, forecast_id: str, fields: Sequence[str]) -> None:
        self.forecast_id = forecast_id
        self.fields = tuple(fields)
        super().__init__(
            f"forecast {forecast_id} is already saved with different {', '.join(self.fields)}"
        )


class StoreSchemaError(RuntimeError):
    """The database file was not written by this version of the store."""


class ForecastStore(Protocol):
    """Where forecasts are saved. Every read returns real or sample data, never both."""

    def save(self, forecasts: Iterable[Forecast]) -> int:
        """Save all forecasts or none. Returns how many were new."""
        ...

    def get(self, forecast_id: str) -> Forecast | None:
        """Return one forecast, or None if the id is unknown."""
        ...

    def latest(
        self,
        instrument_id: str,
        horizon: int | None = None,
        model_id: str | None = None,
        *,
        data_kind: DataKind = DataKind.REAL,
    ) -> list[Forecast]:
        """Return the newest forecast of a stock for each spec and model, newest first."""
        ...

    def session(
        self,
        as_of: date | None,
        horizon: int,
        model_id: str | None = None,
        *,
        data_kind: DataKind = DataKind.REAL,
    ) -> list[Forecast]:
        """Return one model's forecasts for every stock in a session, ordered by instrument.

        ``as_of=None`` means the newest saved session. Without ``model_id``, an approved model is
        preferred, then one with live forecasts over a backfill, then the one created last.
        """
        ...

    def history(
        self,
        instrument_id: str,
        horizon: int,
        limit: int,
        since: date | None = None,
        *,
        data_kind: DataKind = DataKind.REAL,
    ) -> list[Forecast]:
        """Return past forecasts of a stock from all models, newest session first."""
        ...


class SqliteForecastStore:
    """Forecast store in one SQLite file. Safe to share between threads and processes.

    Uses write-ahead logging, so readers are not blocked by a writer. WAL needs a local disk; do
    not put the file on a network share.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._idle: list[sqlite3.Connection] = []
        self._closed = False
        with self._connection() as conn:
            _enable_wal(conn)
            _prepare_schema(conn, self._path)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close all connections. Calls already running finish first and then close theirs."""
        with self._lock:
            self._closed = True
            idle, self._idle = self._idle, []
        for conn in idle:
            conn.close()

    def save(self, forecasts: Iterable[Forecast]) -> int:
        """Save all forecasts or none. Returns how many were new.

        Saving the same forecast again is a no-op and keeps the first ``created_at``,
        ``is_backfill`` and ``model_status``. Any other difference raises ForecastConflictError.
        """
        batch = list(forecasts)
        rows = [_to_row(forecast) for forecast in batch]
        if not rows:
            return 0
        added = 0
        with self._connection() as conn, _write_transaction(conn):
            for forecast, row in zip(batch, rows, strict=True):
                cursor = conn.execute(
                    "INSERT INTO forecasts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (forecast_id) DO NOTHING",
                    row,
                )
                if cursor.rowcount == 1:
                    added += 1
                else:
                    _check_same(conn, forecast)
        return added

    def get(self, forecast_id: str) -> Forecast | None:
        """Return one forecast, or None if the id is unknown."""
        found = self._read("SELECT payload FROM forecasts WHERE forecast_id = ?", (forecast_id,))
        return found[0] if found else None

    def latest(
        self,
        instrument_id: str,
        horizon: int | None = None,
        model_id: str | None = None,
        *,
        data_kind: DataKind = DataKind.REAL,
    ) -> list[Forecast]:
        """Return the newest forecast of a stock for each spec and model, newest first."""
        # SQLite takes the bare column `payload` from the row that holds max(as_of_session).
        return self._read(
            """
            SELECT payload, max(as_of_session) AS newest FROM forecasts
            WHERE data_kind = :kind AND instrument_id = :instrument
              AND (:horizon IS NULL OR horizon = :horizon)
              AND (:model IS NULL OR model_id = :model)
            GROUP BY spec_key, model_id
            ORDER BY newest DESC, horizon, created_at DESC, model_id
            """,
            {
                "kind": data_kind.value,
                "instrument": instrument_id,
                "horizon": horizon,
                "model": model_id,
            },
        )

    def session(
        self,
        as_of: date | None,
        horizon: int,
        model_id: str | None = None,
        *,
        data_kind: DataKind = DataKind.REAL,
    ) -> list[Forecast]:
        """Return one model's forecasts for every stock in a session, ordered by instrument.

        ``as_of=None`` means the newest saved session. Without ``model_id``, an approved model is
        preferred, then one with live forecasts over a backfill, then the one created last.
        """
        # ``where`` is built only from the fixed text below; every value is a bound parameter.
        where = "data_kind = ? AND horizon = ?"
        params: list[str | int] = [data_kind.value, horizon]
        if model_id is not None:
            where += " AND model_id = ?"
            params.append(model_id)
        with self._connection() as conn, _read_snapshot(conn):
            if as_of is None:
                newest = conn.execute(
                    f"SELECT max(as_of_session) FROM forecasts WHERE {where}",  # noqa: S608
                    params,
                ).fetchone()[0]
                if newest is None:
                    return []
            else:
                newest = as_of.isoformat()
            where += " AND as_of_session = ?"
            params.append(newest)
            if model_id is None:
                chosen = conn.execute(
                    f"SELECT model_id FROM forecasts WHERE {where} GROUP BY model_id "  # noqa: S608
                    "ORDER BY max(approved) DESC, min(json_extract(payload, '$.is_backfill')), "
                    "max(created_at) DESC, model_id LIMIT 1",
                    params,
                ).fetchone()
                if chosen is None:
                    return []
                where += " AND model_id = ?"
                params.append(chosen[0])
            # The unary plus stops SQLite from scanning a wider index just to avoid a small sort.
            rows = conn.execute(
                f"SELECT payload FROM forecasts WHERE {where} ORDER BY +instrument_id, spec_key",  # noqa: S608
                params,
            ).fetchall()
        return [Forecast.model_validate_json(row[0]) for row in rows]

    def history(
        self,
        instrument_id: str,
        horizon: int,
        limit: int,
        since: date | None = None,
        *,
        data_kind: DataKind = DataKind.REAL,
    ) -> list[Forecast]:
        """Return past forecasts of a stock from all models, newest session first."""
        if limit < 1:
            raise ValueError("limit must be at least 1")
        return self._read(
            """
            SELECT payload FROM forecasts
            WHERE data_kind = ? AND instrument_id = ? AND horizon = ? AND as_of_session >= ?
            ORDER BY as_of_session DESC, created_at DESC
            LIMIT ?
            """,
            (data_kind.value, instrument_id, horizon, (since or date.min).isoformat(), limit),
        )

    def _read(
        self, sql: str, params: Sequence[str | int] | dict[str, str | int | None]
    ) -> list[Forecast]:
        with self._connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [Forecast.model_validate_json(row[0]) for row in rows]

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Lend a connection to one caller at a time.

        A pool, not thread-local storage: web servers retire worker threads, and a connection tied
        to a dead thread would stay open until the store is closed.
        """
        with self._lock:
            if self._closed:
                raise RuntimeError("the forecast store is closed")
            conn = self._idle.pop() if self._idle else None
        if conn is None:
            conn = _connect(self._path)
        try:
            yield conn
        finally:
            with self._lock:
                keep = not self._closed and len(self._idle) < _MAX_IDLE_CONNECTIONS
                if keep:
                    self._idle.append(conn)
            if not keep:
                conn.close()


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(
        path,
        timeout=_BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,
        check_same_thread=False,
    )
    # Forecasts are written in a few batches a day, so full durability costs nothing noticeable.
    conn.execute("PRAGMA synchronous = FULL")
    return conn


def _enable_wal(conn: sqlite3.Connection) -> None:
    """Switch the file to WAL. SQLite ignores the busy timeout here, so wait by hand."""
    deadline = time.monotonic() + _BUSY_TIMEOUT_MS / 1000
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as error:
            busy = error.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY
            if not busy or time.monotonic() > deadline:
                raise
            time.sleep(0.01)


def _prepare_schema(conn: sqlite3.Connection, path: Path) -> None:
    with _write_transaction(conn):
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == STORE_SCHEMA_VERSION:
            return
        if version != 0 or conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise StoreSchemaError(
                f"{path} has schema version {version}; this code needs {STORE_SCHEMA_VERSION}"
            )
        for statement in _SCHEMA:
            conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {STORE_SCHEMA_VERSION}")


@contextmanager
def _write_transaction(conn: sqlite3.Connection) -> Iterator[None]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


@contextmanager
def _read_snapshot(conn: sqlite3.Connection) -> Iterator[None]:
    """Make several reads see the same state of the database."""
    conn.execute("BEGIN")
    try:
        yield
    finally:
        conn.execute("ROLLBACK")


def _to_row(forecast: Forecast) -> tuple[str | int, ...]:
    for name, value in forecast:
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"forecast {forecast.forecast_id}: {name} must be a finite number")
    return (
        forecast.forecast_id,
        forecast.instrument_id,
        forecast.as_of_session.isoformat(),
        forecast.spec.horizon,
        forecast.spec.key,
        forecast.model_id,
        int(forecast.model_status is ModelStatus.APPROVED),
        forecast.data_kind.value,
        # Fixed width, so that text order is time order.
        utc(forecast.created_at).isoformat(timespec="microseconds"),
        forecast.model_dump_json(),
    )


def _check_same(conn: sqlite3.Connection, forecast: Forecast) -> None:
    row = conn.execute(
        "SELECT payload FROM forecasts WHERE forecast_id = ?", (forecast.forecast_id,)
    ).fetchone()
    saved = Forecast.model_validate_json(row[0]).model_dump(exclude=_NOT_COMPARED)
    new = forecast.model_dump(exclude=_NOT_COMPARED)
    different = [name for name, value in new.items() if saved[name] != value]
    if different:
        raise ForecastConflictError(forecast.forecast_id, different)
