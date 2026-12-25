"""Where the alerts of each organisation are kept, and which process checks and sends them.

On PostgreSQL that is the main database, so any server can answer for them and take over. With
SQLite it is a file for each organisation, on the disk of the one server that there is then.

``packages/monitoring`` is not async, and saving a firing can wait for the network. So the checks
run on an event loop of their own (``Home.checking``), and never hold up the one that serves
requests.
"""

from __future__ import annotations

import asyncio
import fcntl
import os
import re
import socket
import sqlite3
import threading
import time
import uuid
from collections.abc import Coroutine, Iterator, Sequence
from concurrent.futures import Future
from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Protocol, TextIO

import structlog
from harness_monitoring.db import Database, Role, Row, Storage, StorageError
from sqlalchemy import make_url, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncTransaction

from harness_api.context import FIRST_ORGANISATION
from harness_api.db import create_engine

log = structlog.get_logger("harness_api.alerts")

_TTL = 15.0
"""Seconds until another process may take over from one that is gone."""
_ANSWER_SECONDS = 25.0  # more than the database's own limit for a statement
_FILE_WAIT_SECONDS = 30.0
_BATCH = 500
_POOL = 5


def file_of(path: Path, organisation: str) -> Path:
    """Beside the first one's: ``monitoring.db`` and ``monitoring-<id>.db``."""
    if organisation == FIRST_ORGANISATION:
        return path
    return path.with_name(f"{path.stem}-{organisation}{path.suffix}")


class Background:
    """An event loop on a thread of its own."""

    def __init__(self, name: str) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self.loop.run_forever, name=name, daemon=True)
        self._thread.start()

    def submit[T](self, work: Coroutine[Any, Any, T]) -> Future[T]:
        return asyncio.run_coroutine_threadsafe(work, self.loop)

    def close(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(5)
        if not self._thread.is_alive():
            self.loop.close()


class Turn(Protocol):
    """Which process checks and sends the alerts of one organisation."""

    async def take(self) -> bool:
        """False while another process has it."""

    async def keep(self) -> None:
        """Returns when it is no longer ours."""

    async def give_back(self) -> None: ...


class Home(Protocol):
    checking: Background

    def open(self, organisation: str) -> tuple[Any, Turn]:
        """What a ``MonitoringService`` takes as its storage, and whose turn it is. It can wait."""

    def on_closes(self, organisation: str) -> Storage | None:
        """For the worker, which checks each day's close beside the process whose turn it is. None
        when the organisation has no alerts yet. It can wait."""

    def close(self) -> None: ...


# --- a file for each organisation -----------------------------------------------------------------


class FileTurn:
    """A lock beside the file. The system gives it back when the process ends."""

    def __init__(self, path: Path) -> None:
        self._path = _lock_of(path)
        self._lock: TextIO | None = None

    async def take(self) -> bool:
        self._lock = _locked(self._path)
        return self._lock is not None

    async def keep(self) -> None:
        await asyncio.Event().wait()

    async def give_back(self) -> None:
        if self._lock is not None:
            self._lock.close()
            self._lock = None


def _lock_of(path: Path) -> Path:
    return path.with_name(path.name + ".lock")


def _locked(path: Path) -> TextIO | None:
    lock = path.open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return None
    return lock


class FileHome:
    def __init__(self, path: Path) -> None:
        self._path = path
        self.checking = Background("alerts")

    def open(self, organisation: str) -> tuple[Path, FileTurn]:
        path = file_of(self._path, organisation)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path, FileTurn(path)

    def on_closes(self, organisation: str) -> Storage | None:
        path = file_of(self._path, organisation)
        # The API makes it, and nobody has an alert before that.
        return Database(path) if path.exists() else None

    def close(self) -> None:
        self.checking.close()


# --- the main database ----------------------------------------------------------------------------

# In each transaction: whose rows it is about, the names that the package's SQL uses, one writer at
# a time, and an end for a process that stops half way and would hold up the others.
_BEGIN = text(
    "SELECT set_config('app.organisation_id', :organisation, true), "
    "set_config('app.across', '', true), "
    "set_config('search_path', 'alerts, public', true), "
    "set_config('idle_in_transaction_session_timeout', '10000', true)"
)
_ONE_WRITER = text("SELECT pg_advisory_xact_lock(7203115, hashtext(:organisation))")
_TAKE = """
    INSERT INTO public.alert_leases AS l (organisation_id, holder, token, expires_at)
    VALUES (?1, ?2, 1, clock_timestamp() + make_interval(secs => ?3))
    ON CONFLICT (organisation_id) DO UPDATE
        SET holder = excluded.holder, token = l.token + 1, expires_at = excluded.expires_at
        WHERE l.expires_at <= clock_timestamp()
    RETURNING token
"""
_MINE = "token = ?1 AND expires_at > clock_timestamp()"
_RENEW = (
    "UPDATE leases SET expires_at = clock_timestamp() + make_interval(secs => ?2) "  # noqa: S608
    f"WHERE {_MINE} RETURNING token"
)
# The row stays locked until the commit, so nobody can take over in between.
_FENCE = f"SELECT 1 FROM leases WHERE {_MINE} FOR SHARE"  # noqa: S608 - our own constant
_GIVE_BACK = "UPDATE leases SET expires_at = clock_timestamp() WHERE token = ?1"


@lru_cache(maxsize=256)
def _for_postgres(sql: str) -> str:
    """``?`` and ``?1`` are ``$1`` there."""
    count = iter(range(1, 100_000))
    return re.sub(r"\?(\d*)", lambda found: f"${found[1] or next(count)}", sql)


class AlertDatabase:
    """The connections for the alerts of all organisations. Any thread but its own may call it."""

    def __init__(self, url: str) -> None:
        self._background = Background("alerts-database")
        self._engine = create_engine(url, _POOL)

    def call[T](self, work: Coroutine[Any, Any, T]) -> T:
        """Wait for it on this thread."""
        waiting = self._background.submit(work)
        try:
            return waiting.result(_ANSWER_SECONDS)
        except (SQLAlchemyError, OSError, TimeoutError) as error:
            waiting.cancel()
            # Not its text: it can hold what a query was about.
            raise StorageError(f"the database: {type(error).__name__}") from error

    async def answer[T](self, work: Coroutine[Any, Any, T]) -> T:
        """The same without holding up the caller's event loop."""
        return await asyncio.wrap_future(self._background.submit(work))

    async def begin(self, organisation: str) -> tuple[AsyncConnection, AsyncTransaction]:
        connection = await self._engine.connect()
        try:
            transaction = await connection.begin()
            await connection.execute(_BEGIN, {"organisation": organisation})
        except BaseException:
            await connection.close()
            raise
        return connection, transaction

    async def run(
        self, organisation: str, sql: str, params: Sequence[Any]
    ) -> tuple[Sequence[Row], int]:
        """One statement in a transaction of its own."""
        connection, transaction = await self.begin(organisation)
        try:
            found = await execute(connection, sql, params)
            await transaction.commit()
        finally:
            await connection.close()
        return found

    def close(self) -> None:
        self.call(self._engine.dispose())
        self._background.close()


async def execute(
    connection: AsyncConnection, sql: str, params: Sequence[Any]
) -> tuple[Sequence[Row], int]:
    result = await connection.exec_driver_sql(_for_postgres(sql), tuple(params))
    rows: Sequence[Row] = result.mappings().all() if result.returns_rows else ()
    return rows, result.rowcount


class LeaseTurn:
    """A row in the database that runs out unless it is renewed. The database's clock decides."""

    def __init__(self, database: AlertDatabase, organisation: str) -> None:
        self._database = database
        self._organisation = organisation
        self._holder = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self._ttl = _TTL
        self._until = 0.0
        self.token: int | None = None

    async def _ask(self, sql: str, *params: Any) -> bool:
        asked = time.monotonic()  # before the call: the expiry is counted from no earlier than this
        rows, _ = await self._database.answer(self._database.run(self._organisation, sql, params))
        if not rows:
            return False
        self.token, self._until = int(rows[0]["token"]), asked + self._ttl
        return True

    async def take(self) -> bool:
        return await self._ask(_TAKE, self._organisation, self._holder, self._ttl)

    async def keep(self) -> None:
        while True:
            await asyncio.sleep(self._ttl / 3)
            try:
                if not await self._ask(_RENEW, self.token, self._ttl):
                    break
            except (SQLAlchemyError, OSError, TimeoutError) as error:
                log.warning("alerts_lease_not_renewed", error=type(error).__name__)
                if time.monotonic() > self._until - self._ttl / 3:
                    break
        self.token = None

    async def give_back(self) -> None:
        """Let another process start at once, after a clean stop."""
        token, self.token = self.token, None
        if token is None:
            return
        try:
            await self._database.answer(
                self._database.run(self._organisation, _GIVE_BACK, (token,))
            )
        except (SQLAlchemyError, OSError, TimeoutError) as error:  # then it runs out by itself
            log.warning("alerts_lease_not_given_back", error=type(error).__name__)


class PostgresStorage:
    """``harness_monitoring.db.Storage`` on the main database, for one organisation.

    With ``turn``, a transaction is refused unless this process is still the one that checks. A
    process that was stopped for a while and wakes up can't save what another has seen since.
    """

    def __init__(
        self, database: AlertDatabase, organisation: str, turn: LeaseTurn | None = None
    ) -> None:
        self._database = database
        self._organisation = organisation
        self._turn = turn
        self._lock = threading.RLock()
        self._open: AsyncConnection | None = None
        self._versions = 0

    @contextmanager
    def transaction(self, *, durable: bool = False) -> Iterator[None]:
        """A commit is always on the disk of the database, with or without ``durable``."""
        with self._lock:
            if self._open is not None:
                yield
                return
            self._open, transaction = self._database.call(self._begin())
            try:
                yield
                self._database.call(transaction.commit())
            finally:
                # Whatever wasn't committed is rolled back.
                connection, self._open = self._open, None
                self._database.call(connection.close())

    async def _begin(self) -> tuple[AsyncConnection, AsyncTransaction]:
        connection, transaction = await self._database.begin(self._organisation)
        try:
            await connection.execute(_ONE_WRITER, {"organisation": self._organisation})
            if self._turn is not None:
                token = self._turn.token
                if token is None or not (await execute(connection, _FENCE, (token,)))[0]:
                    raise StorageError("another process checks these alerts now")
        except BaseException:
            await connection.close()
            raise
        return connection, transaction

    def _run(self, sql: str, params: Sequence[Any]) -> tuple[Sequence[Row], int]:
        with self._lock:
            if self._open is not None:
                return self._database.call(execute(self._open, sql, params))
            return self._database.call(self._database.run(self._organisation, sql, params))

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        return self._run(sql, params)[1]

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        if not rows:
            return
        with self.transaction():
            connection = self._open
            assert connection is not None  # noqa: S101 - for the type checker
            many = [tuple(row) for row in rows]
            self._database.call(_many(connection, _for_postgres(sql), many))

    def all(self, sql: str, params: Sequence[Any] = ()) -> Sequence[Row]:
        return self._run(sql, params)[0]

    def one(self, sql: str, params: Sequence[Any] = ()) -> Row | None:
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def version(self) -> int:
        """Always another one: what follows is one read of an index, and asking costs as much."""
        self._versions += 1
        return self._versions

    def probe(self) -> int:
        self.execute("UPDATE leases SET holder = holder")
        row = self.one("SELECT version_num FROM public.alembic_version")
        return 0 if row is None else int(row["version_num"])

    def last_number(self, table: str) -> int:
        row = self.one("SELECT last FROM numbers WHERE kind = ?", (table,))
        return 0 if row is None else int(row["last"])

    def close(self) -> None:
        """The connections belong to ``AlertDatabase``."""


async def _many(connection: AsyncConnection, sql: str, rows: list[tuple[Any, ...]]) -> None:
    await connection.exec_driver_sql(sql, rows)


class DatabaseHome:
    def __init__(self, url: str, files: Path) -> None:
        self._database = AlertDatabase(url)
        self._files = files
        self.checking = Background("alerts")

    def open(self, organisation: str) -> tuple[Any, LeaseTurn]:
        move_file(self._database, organisation, file_of(self._files, organisation))
        turn = LeaseTurn(self._database, organisation)

        def storage(role: Role) -> Storage:
            ours = role in ("live", "send", "work")
            return PostgresStorage(self._database, organisation, turn if ours else None)

        return storage, turn

    def on_closes(self, organisation: str) -> Storage | None:
        storage = PostgresStorage(self._database, organisation)
        file = file_of(self._files, organisation)
        if file.exists() and not _moved(storage) and not _has_history(storage):
            raise StorageError("the API has not copied the older alerts yet")
        return storage

    def close(self) -> None:
        self.checking.close()
        self._database.close()


def open_home(url: str, files: Path) -> Home:
    if make_url(url).get_backend_name() == "sqlite":
        return FileHome(files)
    return DatabaseHome(url, files)


# --- from the file to the database ----------------------------------------------------------------

# Parents before children.
_TABLES = (
    "alert_rules",
    "alert_state",
    "alert_firings",
    "bars",
    "seen_events",
    "notifications",
    "deliveries",
    "inbox",
    "forecasts",
    "forecast_outcomes",
    "thesis_events",
    "model_states",
    "audit_log",
)


def move_file(database: AlertDatabase, organisation: str, file: Path) -> bool:
    """Copy the alerts that an older version kept in ``file``, once. The file stays as it is.

    All or nothing, so after a crash the next start does it from the beginning. True when it copied.
    """
    storage = PostgresStorage(database, organisation)
    if not file.exists() or _moved(storage):
        return False
    with _nobody_writes(file), _copy_of(file) as old, storage.transaction():
        if _moved(storage):  # another process was first
            return False
        if _has_history(storage):
            # Two histories can't be joined. This happens when the file was missing at first.
            log.error("alerts_file_not_moved", file=str(file), reason="there are newer alerts")
            return False
        count = sum(_copy_table(old, storage, table) for table in _TABLES)
        for row in old.all("SELECT name, seq FROM sqlite_sequence"):
            number = (row["seq"], row["name"])
            if not storage.execute(
                "UPDATE numbers SET last = GREATEST(last, ?1) WHERE kind = ?2", number
            ):  # all its rows were removed, and that has to show here too
                storage.execute("INSERT INTO numbers (last, kind) VALUES (?1, ?2)", number)
        storage.execute("INSERT INTO moves (moved_at) VALUES (now())")
    log.info("alerts_file_moved", file=str(file), rows=count)
    return True


def _moved(storage: PostgresStorage) -> bool:
    return storage.one("SELECT 1 FROM moves") is not None


def _has_history(storage: PostgresStorage) -> bool:
    return storage.one("SELECT 1 FROM audit_log LIMIT 1") is not None


def _copy_table(old: Database, storage: PostgresStorage, table: str) -> int:
    # It leaves out the column that the database works out itself.
    names = [row["name"] for row in old.all(f"PRAGMA table_info({table})")]
    order = {"bars": "start_us", "seen_events": "seen_us"}.get(table, "rowid")
    rows = [
        # PostgreSQL has no text with a zero byte in it.
        [v.replace("\0", "") if isinstance(v, str) else v for v in row]
        for row in old.all(f"SELECT {', '.join(names)} FROM {table} ORDER BY {order}")  # noqa: S608
    ]
    places = ", ".join("?" * len(names))
    insert = f"INSERT INTO {table} ({', '.join(names)}) VALUES ({places})"  # noqa: S608
    for start in range(0, len(rows), _BATCH):
        storage.executemany(insert, rows[start : start + _BATCH])
    return len(rows)


@contextmanager
def _nobody_writes(file: Path) -> Iterator[None]:
    """Wait for a process of the version before this one to end. It holds this lock as it runs."""
    until = time.monotonic() + _FILE_WAIT_SECONDS
    while (lock := _locked(_lock_of(file))) is None:
        if time.monotonic() > until:
            raise RuntimeError(f"Another process still keeps its alerts in {file}. Stop it first.")
        time.sleep(0.2)
    with lock:
        yield


@contextmanager
def _copy_of(file: Path) -> Iterator[Database]:
    """A copy with the newest tables, so that the file itself isn't changed."""
    with TemporaryDirectory() as folder:
        path = Path(folder) / "alerts.db"
        with closing(sqlite3.connect(file)) as live, closing(sqlite3.connect(path)) as copy:
            live.backup(copy)
        with closing(Database(path)) as old:
            yield old
