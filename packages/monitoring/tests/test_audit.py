"""The audit log's hash chain: a row changed, removed or put in is found, whichever it is."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path
from threading import Barrier

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from harness_monitoring.chain import GENESIS, canonical_json, chain_hash
from harness_monitoring.clock import ManualClock
from harness_monitoring.db import Database
from harness_monitoring.ops.audit import AuditLog, main

NOW = datetime(2026, 12, 22, 5, tzinfo=UTC)
COLUMNS = ("at_us", "actor", "action", "object_id", "detail")
texts = st.text(st.characters(exclude_categories=["Cs"]), max_size=8)
entries = st.lists(
    st.tuples(texts, texts, texts, st.dictionaries(texts, texts | st.integers() | st.none())),
    min_size=1,
    max_size=6,
)


def _filled(rows: list[tuple[str, str, str, dict[str, object]]]) -> Database:
    db = Database(":memory:")
    log = AuditLog(db, ManualClock(NOW))
    for actor, action, object_id, detail in rows:
        log.record(actor, action, object_id, detail)
    assert log.first_broken_seq() is None
    for change in ("update", "delete"):
        db.execute(f"DROP TRIGGER audit_log_no_{change}")
    return db


def _broken(db: Database) -> int | None:
    return AuditLog(db, ManualClock(NOW)).first_broken_seq()


@settings(max_examples=60, deadline=None)
@given(rows=entries, data=st.data())
def test_a_changed_row_is_the_first_that_does_not_fit(
    rows: list[tuple[str, str, str, dict[str, object]]], data: st.DataObject
) -> None:
    with closing(_filled(rows)) as db:
        seq = data.draw(st.integers(1, len(rows)))
        column = data.draw(st.sampled_from([*COLUMNS, "prev_hash", "hash"]))
        new = "7" if column == "at_us" else "'changed by hand'"
        db.execute(f"UPDATE audit_log SET {column}={new} WHERE seq=?", (seq,))  # noqa: S608
        assert _broken(db) == seq


@settings(max_examples=60, deadline=None)
@given(rows=entries, data=st.data())
def test_a_removed_row_is_named_even_at_the_end(
    rows: list[tuple[str, str, str, dict[str, object]]], data: st.DataObject
) -> None:
    with closing(_filled(rows)) as db:
        seq = data.draw(st.integers(1, len(rows)))
        db.execute("DELETE FROM audit_log WHERE seq=?", (seq,))
        assert _broken(db) == seq


@settings(max_examples=60, deadline=None)
@given(rows=entries, data=st.data(), correct_hash=st.booleans())
def test_a_row_put_in_between_breaks_the_chain(
    rows: list[tuple[str, str, str, dict[str, object]]], data: st.DataObject, correct_hash: bool
) -> None:
    """The later rows are renumbered to make room, and the new one may have a correct hash."""
    with closing(_filled(rows)) as db:
        seq = data.draw(st.integers(1, len(rows)))
        db.execute("UPDATE audit_log SET seq=seq+1000 WHERE seq>=?", (seq,))
        db.execute("UPDATE audit_log SET seq=seq-999 WHERE seq>=1000")
        before = db.one("SELECT hash FROM audit_log WHERE seq=?", (seq - 1,))
        prev = before["hash"] if before else GENESIS
        forged = dict(zip(COLUMNS, (1, "nobody", "order", "x", canonical_json({})), strict=True))
        digest = chain_hash(prev, forged) if correct_hash else "f" * 64
        db.execute(
            "INSERT INTO audit_log VALUES (?,?,?,?,?,?,?,?)",
            (seq, *forged.values(), prev, digest),
        )
        # A row with a correct hash fits the one before it. The next row gives it away.
        assert _broken(db) == (seq + 1 if correct_hash else seq)


def test_two_writers_give_one_chain(db_path: Path) -> None:
    with closing(Database(db_path)) as one, closing(Database(db_path)) as two:
        together = Barrier(2, timeout=30)

        def write(name: str, db: Database) -> None:
            log = AuditLog(db, ManualClock(NOW))
            for n in range(500):
                together.wait()  # both ask for each pair of rows at the same moment
                log.record(name, "test", str(n))

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(write, ("one", "two"), (one, two)))
        rows = one.all("SELECT seq, actor FROM audit_log ORDER BY seq")
        assert [row["seq"] for row in rows] == list(range(1, 1001))
        for first, second in batched((row["actor"] for row in rows), 2):
            assert {first, second} == {"one", "two"}
        assert AuditLog(one, ManualClock(NOW)).first_broken_seq() is None


def test_the_command_names_the_first_bad_row(
    db_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with closing(Database(db_path)) as db:
        log = AuditLog(db, ManualClock(NOW))
        for n in range(3):
            log.record("me", "test", str(n))
        assert main(["verify", str(db_path)]) == 0  # while the app has it open
    assert main(["verify", str(db_path)]) == 0
    assert capsys.readouterr().out == "ok\nok\n"
    with closing(sqlite3.connect(db_path)) as raw, raw:
        raw.execute("DROP TRIGGER audit_log_no_update")
        raw.execute("UPDATE audit_log SET actor='nobody' WHERE seq=2")
    assert main(["verify", str(db_path)]) == 1
    assert "row 2" in capsys.readouterr().out


def test_the_command_makes_no_new_file(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["verify", str(tmp_path / "typo.db")])
    assert list(tmp_path.iterdir()) == []
