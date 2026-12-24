"""Where everything is kept: the interface, and SQLite as the storage that needs no server.

SQLite runs in WAL mode, with explicit transactions and numbered migrations. Each component opens
its own ``Database`` on the same file, so a long scorecard query never holds up the alert path.
``durable=True`` forces the write to disk before the call returns.

An app can bring another ``Storage``. The SQL of this package is what SQLite and PostgreSQL both
take, with ``?`` and ``?1`` for the values: no ``json_each``, no ``INSERT OR``, a number and not a
truth value where one is compared, a ``CASE`` where a comparison is counted, and
``(column=?1 OR ?1 IS NULL)`` in that order, since the first use of a value gives it its type.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, Literal, Protocol

from .schema import MIGRATIONS

NO_LIMIT = 2**63 - 1
"""For ``LIMIT``, where every row is wanted."""


def marks(values: Sequence[Any]) -> str:
    """The places for ``values`` in ``IN (...)``. It can't be empty."""
    return ",".join("?" * len(values))


class StorageError(Exception):
    """Another storage than SQLite could not read or save."""


STORAGE_ERRORS = (sqlite3.Error, StorageError)


class Row(Protocol):
    def __getitem__(self, name: str, /) -> Any: ...


class Storage(Protocol):
    """What the package needs of a database. Any thread may call it, and calls are serialised.

    Only one transaction at a time changes the rows of one service, whichever process it is in.
    Reading a chain's end and adding to it inside ``transaction`` is therefore safe.
    """

    def transaction(self, *, durable: bool = False) -> AbstractContextManager[None]:
        """All or nothing. A nested call joins the outer transaction."""

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Run one write and return the number of rows it changed."""

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None: ...

    def all(self, sql: str, params: Sequence[Any] = ()) -> Sequence[Row]: ...

    def one(self, sql: str, params: Sequence[Any] = ()) -> Row | None: ...

    def version(self) -> int:
        """Another number than last time once someone else may have written."""

    def probe(self) -> int:
        """Make a real write that changes nothing. Returns the version of the tables."""

    def last_number(self, table: str) -> int:
        """The highest ``seq`` that ``table`` ever gave out, or 0."""

    def close(self) -> None: ...


Role = Literal["live", "send", "work", "api", "health"]
"""What a service opens a storage for. ``live``, ``send`` and ``work`` belong to the one process
that checks and sends. ``api`` and ``health`` are used in every process."""


class Database:
    def __init__(self, path: Path | str, *, busy_timeout_ms: int = 5_000) -> None:
        self.path = str(path)
        self._lock = threading.RLock()
        self._depth = 0
        self._conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        # Without it, INSERT OR REPLACE removes a row without firing the append-only triggers.
        self._conn.execute("PRAGMA recursive_triggers=ON")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._migrate()

    def _migrate(self) -> None:
        with self.transaction(durable=True):
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY)"
            )
            row = self._conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
            current = row["v"] or 0
            if current > len(MIGRATIONS):
                raise RuntimeError(
                    f"database is at version {current}, newer than this code ({len(MIGRATIONS)})"
                )
            for number, statements in enumerate(MIGRATIONS, start=1):
                if number > current:
                    for statement in statements:
                        self._conn.execute(statement)
                    self._conn.execute("INSERT INTO schema_version VALUES (?)", (number,))

    @contextmanager
    def transaction(self, *, durable: bool = False) -> Iterator[None]:
        """All or nothing. A nested call joins the outer transaction."""
        with self._lock:
            if self._depth:
                self._depth += 1
                try:
                    yield
                finally:
                    self._depth -= 1
                return
            self._conn.execute(f"PRAGMA synchronous={'FULL' if durable else 'NORMAL'}")
            self._conn.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
            finally:
                self._depth = 0

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Run one write and return the number of rows it changed."""
        with self._lock:
            return self._conn.execute(sql, params).rowcount

    def executemany(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        with self._lock:
            self._conn.executemany(sql, rows)

    def all(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self._lock:
            row: sqlite3.Row | None = self._conn.execute(sql, params).fetchone()
            return row

    def version(self) -> int:
        """SQLite changes this number when another connection writes to the file."""
        row = self.one("PRAGMA data_version")
        return -1 if row is None else int(row[0])

    def probe(self) -> int:
        row = self.one("SELECT MAX(version) AS v FROM schema_version")
        with self.transaction():
            self.execute("UPDATE schema_version SET version=version")
        return 0 if row is None else int(row["v"])

    def last_number(self, table: str) -> int:
        row = self.one("SELECT seq FROM sqlite_sequence WHERE name=?", (table,))
        return 0 if row is None else int(row["seq"])

    def close(self) -> None:
        with self._lock:
            self._conn.close()
