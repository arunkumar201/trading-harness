"""Alerts in the main database: one process at a time, one customer at a time, and the old files."""

from __future__ import annotations

import asyncio
import hashlib
import os
import signal
import sqlite3
import sys
from collections.abc import AsyncIterator, Iterator
from contextlib import closing
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from api_support import PROVIDER, Connect, until
from harness.calendar import SessionCalendar
from harness_api import alert_storage
from harness_api.alert_storage import (
    AlertDatabase,
    DatabaseHome,
    LeaseTurn,
    PostgresStorage,
    file_of,
    move_file,
    open_home,
)
from harness_api.db import create_engine
from harness_monitoring.alerts.rules import AlertSpec
from harness_monitoring.alerts.store import AlertStore
from harness_monitoring.clock import ManualClock, SystemClock
from harness_monitoring.daily import DayCheck
from harness_monitoring.db import StorageError
from harness_monitoring.harness_bridge import HarnessCalendar, ProviderHistory
from harness_monitoring.notify.outbox import Outbox
from harness_monitoring.ops.audit import AuditLog
from harness_monitoring.service import MonitoringService
from sqlalchemy.ext.asyncio import AsyncEngine
from test_alerts import ALERT, WEBHOOK, call, message
from test_postgres import ALERTS, RECORDS, run, run_for
from test_trust import files

pytestmark = pytest.mark.integration


@pytest.fixture
def database(postgres_as_app: str) -> Iterator[AlertDatabase]:
    """Signed in as the app does on a server."""
    opened = AlertDatabase(postgres_as_app)
    yield opened
    opened.close()


@pytest.fixture
async def owner(postgres_as_app: str, postgres_server: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(postgres_server)
    yield engine
    await engine.dispose()


def service(storage: Any) -> MonitoringService:
    calendar = HarnessCalendar(SessionCalendar(assume_weekdays=True))
    return MonitoringService(storage, calendar, ProviderHistory(PROVIDER))


def spec(name: str) -> AlertSpec:
    return AlertSpec.model_validate(ALERT | {"name": name})


# --- two processes -------------------------------------------------------------------------------


@pytest.mark.parametrize("step", ["firing", "saved", "sent", "marking"])
async def test_one_price_move_is_one_alert_when_its_process_is_killed(
    step: str, postgres_as_app: str, owner: AsyncEngine, tmp_path: Path
) -> None:
    storage_url = {"DATABASE_URL": postgres_as_app, **WEBHOOK}
    started: list[asyncio.subprocess.Process] = []

    async def start(until_step: str) -> asyncio.subprocess.Process:
        script = Path(__file__).with_name("alert_process.py")
        process = await asyncio.create_subprocess_exec(
            *(sys.executable, str(script), until_step, str(tmp_path)),
            env=os.environ | storage_url,
        )
        started.append(process)
        return process

    async def there(name: str) -> bool:
        return (tmp_path / name).exists()

    database = AlertDatabase(postgres_as_app)
    try:
        storage = PostgresStorage(database, "default")
        rule = AlertSpec.model_validate(ALERT | {"channels": ["in_app", "webhook"]})
        await asyncio.to_thread(lambda: service(lambda _: storage).alerts.create(rule, "test"))
        first = await start(step)
        await until(lambda: there(step), 60)
        await start("never")
        await until(lambda: there("up-never"), 60)
        first.send_signal(signal.SIGKILL)

        async def delivered() -> bool:
            sent = "SELECT count(*) FROM alert_deliveries WHERE status = 'sent'"
            return bool(await run(owner, sent) == 2)

        await until(delivered, 60)
        await asyncio.sleep(1)  # the prices go on, and nothing more may come
    finally:
        for process in started:
            if process.returncode is None:
                process.kill()
            await process.wait()
        await asyncio.to_thread(database.close)
    for table in ("alert_firings", "alert_messages", "alert_inbox"):
        assert await run(owner, f"SELECT count(*) FROM {table}") == 1, table  # noqa: S608
    assert await run(owner, "SELECT token FROM alert_leases") == 2
    sent = (tmp_path / "sent").read_text().split()
    # A receiver drops an id that it has seen, so a send that was cut off may come twice.
    assert len(set(sent)) == 1
    assert len(sent) == (2 if step in ("sent", "marking") else 1)


async def test_a_process_that_lost_its_turn_can_save_nothing(
    database: AlertDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(alert_storage, "_TTL", 0.5)
    slow, next_one = LeaseTurn(database, "aaa"), LeaseTurn(database, "aaa")
    ours, theirs = (PostgresStorage(database, "aaa", turn) for turn in (slow, next_one))
    probe = "INSERT INTO bars VALUES ('S', '1m', 0, ?, '1', 1)"

    def write(storage: PostgresStorage, start: int) -> None:
        with storage.transaction():
            storage.execute(probe, (start,))

    with pytest.raises(StorageError, match="another process"):  # it never had it
        await asyncio.to_thread(write, ours, 1)
    assert await slow.take()
    assert not await next_one.take()
    assert await LeaseTurn(database, "bbb").take(), "each organisation has its own"
    await asyncio.to_thread(write, ours, 2)
    await asyncio.sleep(0.6)  # it stood still and renewed nothing
    assert await next_one.take()
    with pytest.raises(StorageError, match="another process"):
        await asyncio.to_thread(write, ours, 3)
    await asyncio.wait_for(slow.keep(), 5)  # and it finds out
    assert slow.token is None
    await asyncio.to_thread(write, theirs, 4)
    await next_one.give_back()
    assert await slow.take(), "after a clean stop nobody has to wait"
    found = await asyncio.to_thread(ours.all, "SELECT start_us FROM bars ORDER BY 1")
    assert [row["start_us"] for row in found] == [2, 4]


# --- one customer at a time ----------------------------------------------------------------------


async def test_one_organisation_never_reaches_the_alerts_of_another(
    owner: AsyncEngine, postgres_server: str, postgres_as_app: str
) -> None:
    for organisation in ("aaa", "bbb"):
        await run(owner, RECORDS.replace("ORG", organisation))
    filled = set(ALERTS) - {"alert_targets", "alert_leases", "alert_moves"}
    names = {
        **{table: table for table in ("alert_rules", "alert_firings")},
        **{"alert_states": "alert_state", "alert_bars": "bars", "alert_inbox": "inbox"},
        **{"alert_messages": "notifications", "alert_deliveries": "deliveries"},
        **{"alert_forecasts": "forecasts", "alert_outcomes": "forecast_outcomes"},
        **{"alert_thesis_events": "thesis_events", "alert_model_states": "model_states"},
        **{"alert_audit": "audit_log", "alert_numbers": "numbers"},
        "alert_seen_events": "seen_events",
    }
    assert set(names) == filled, "a new table belongs in this test"

    def look(url: str) -> None:
        database = AlertDatabase(url)
        try:
            ours, nobody = (PostgresStorage(database, name) for name in ("aaa", "ccc"))
            for table, name in names.items():
                expected = 6 if table == "alert_numbers" else 1
                assert len(ours.all(f"SELECT * FROM {name}")) == expected, table  # noqa: S608
                assert not nobody.all(f"SELECT * FROM {name}"), table  # noqa: S608
            assert ours.one("SELECT title FROM notifications")["title"] == "Of aaa"  # type: ignore[index]
            for change in (
                "UPDATE alert_rules SET status = 'archived'",
                "UPDATE inbox SET read_us = NULL",
                "UPDATE deliveries SET status = 'dead'",
                "DELETE FROM bars",
            ):
                assert nobody.execute(change) == 0
                assert ours.execute(change) == 1
        finally:
            database.close()

    await asyncio.to_thread(look, postgres_as_app)
    kept = "SELECT status FROM alert_rules WHERE organisation_id = 'bbb'"
    assert await run_for("bbb", owner, kept) == "active"
    # The app must never sign in as a superuser, whom row security doesn't stop. The views do.
    await run(owner, "DELETE FROM alert_bars; UPDATE alert_rules SET status = 'active'")
    await run(
        owner,
        "INSERT INTO alert_bars (organisation_id, instrument_id, interval, is_sample, start_us, "
        "close) VALUES ('aaa', 'S', '1m', 0, 1, '10'), ('bbb', 'S', '1m', 0, 1, '10')",
    )
    await asyncio.to_thread(look, postgres_server)
    assert await run_for("bbb", owner, kept) == "active"


async def test_no_name_of_an_alert_makes_the_others_unreadable(database: AlertDatabase) -> None:
    """PostgreSQL can't turn a zero character inside JSON into text, and refuses the whole query."""

    def check() -> None:
        ours = service(lambda _: PostgresStorage(database, "aaa"))
        names = ["Kept", "a\0b", 'x","instrument_id":"NSE:OTHER', "a\\u0000"]
        for name in names:
            ours.alerts.create(spec(name), "asha")
        assert [rule.spec.name for rule in ours.alerts.list()] == names[::-1]
        assert len(ours.alerts.list(instrument_id=ALERT["instrument_id"])) == len(names)
        assert ours.engine.tick() == ()

    await asyncio.to_thread(check)


# --- from the files ------------------------------------------------------------------------------


def _fill(file: Path) -> None:
    old = service(file)
    kept = old.alerts.create(spec("Kept"), "asha")
    old.alerts.pause(old.alerts.create(spec("Paused"), "asha").rule_id, "asha")
    old.alerts.archive(old.alerts.create(spec("Deleted"), "asha").rule_id, "asha")
    old.seen.new("news", ["read"])
    outbox = Outbox(old._api_db, SystemClock())
    for number in range(3):
        outbox.enqueue(
            dedupe_key=str(number),
            kind="alert",
            title=f"Message {number}",
            body="",
            severity="info",
            channels=["in_app", "webhook"],
            ref_id=kept.rule_id,
        )
    old.close()
    with closing(sqlite3.connect(file)) as raw, raw:  # as a dispatcher leaves them
        raw.execute("UPDATE deliveries SET status = 'sent' WHERE channel = 'in_app'")
        raw.execute(
            "INSERT INTO inbox (seq, notification_id, delivered_us, read_us) "
            "SELECT rowid + 10, notification_id, 1, CASE WHEN title = 'Message 0' THEN 5 END "
            "FROM notifications ORDER BY title"
        )


_CONTENT = {
    "alert_rules": "rule_id, revision, status, spec, created_us, updated_us, instrument_id",
    "notifications": "notification_id, dedupe_key, kind, title, body, severity, ref_id, created_us",
    "deliveries": "notification_id, channel, status, attempts, next_attempt_us, updated_us",
    "inbox": "seq, notification_id, delivered_us, read_us",
    "audit_log": "seq, at_us, actor, action, object_id, detail, prev_hash, hash",
}


def _content(storage: Any) -> dict[str, list[tuple[Any, ...]]]:
    return {
        table: sorted(
            tuple(row[name] for name in columns.split(", "))
            for row in storage.all(f"SELECT {columns} FROM {table}")  # noqa: S608
        )
        for table, columns in _CONTENT.items()
    }


async def test_a_file_is_moved_once_and_stays_as_it_is(
    database: AlertDatabase, tmp_path: Path
) -> None:
    file = file_of(tmp_path / "monitoring.db", "aaa")

    def check() -> None:
        _fill(file)
        before = hashlib.sha256(file.read_bytes()).hexdigest()
        assert move_file(database, "aaa", file)
        with closing(sqlite3.connect(file)) as raw:
            raw.row_factory = sqlite3.Row
            old = {
                table: sorted(tuple(row) for row in raw.execute(f"SELECT {names} FROM {table}"))  # noqa: S608
                for table, names in _CONTENT.items()
            }
        storage = PostgresStorage(database, "aaa")
        assert _content(storage) == old
        assert [len(rows) for rows in old.values()] == [3, 3, 6, 3, 5]
        assert hashlib.sha256(file.read_bytes()).hexdigest() == before

        moved = service(lambda _: storage)
        assert [rule.spec.name for rule in moved.alerts.list()] == ["Paused", "Kept"]
        assert moved.inbox.unread_count() == 2
        assert moved.seen.new("news", ["read", "unread"]) == {"unread"}
        assert moved.audit.first_broken_seq() is None
        # What happens afterwards isn't undone by the next start.
        moved.inbox.mark_read([item.notification.notification_id for item in moved.inbox.list()])
        moved.alerts.archive(moved.alerts.list()[0].rule_id, "asha")
        assert moved.audit.first_broken_seq() is None, "the chain goes on"
        after = _content(storage)
        assert not move_file(database, "aaa", file)
        assert _content(storage) == after
        assert not any(_content(PostgresStorage(database, "bbb")).values())

    await asyncio.to_thread(check)


async def test_a_move_does_not_hide_that_the_whole_log_was_removed(
    database: AlertDatabase, tmp_path: Path
) -> None:
    file = tmp_path / "monitoring.db"

    def check() -> None:
        _fill(file)
        with closing(sqlite3.connect(file)) as raw, raw:
            raw.execute("DROP TRIGGER audit_log_no_delete")
            raw.execute("DELETE FROM audit_log")
        assert move_file(database, "default", file)
        moved = service(lambda _: PostgresStorage(database, "default"))
        assert moved.audit.first_broken_seq() == 1

    await asyncio.to_thread(check)


async def test_a_move_that_breaks_off_leaves_nothing_and_is_done_again(
    database: AlertDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "monitoring.db"
    copy = alert_storage._copy_table

    def broken(old: Any, storage: Any, table: str) -> int:
        if table == "inbox":
            raise OSError("the disk went away")
        return copy(old, storage, table)

    def check() -> None:
        _fill(file)
        monkeypatch.setattr(alert_storage, "_copy_table", broken)
        with pytest.raises(OSError, match="went away"):
            move_file(database, "default", file)
        storage = PostgresStorage(database, "default")
        assert not any(_content(storage).values())
        monkeypatch.setattr(alert_storage, "_copy_table", copy)
        assert move_file(database, "default", file)
        assert len(_content(storage)["inbox"]) == 3

    await asyncio.to_thread(check)


async def test_a_file_that_is_still_in_use_is_not_moved(
    database: AlertDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(alert_storage, "_FILE_WAIT_SECONDS", 0.1)
    file = tmp_path / "monitoring.db"
    await asyncio.to_thread(_fill, file)
    old = alert_storage.FileTurn(file)
    assert await old.take()
    with pytest.raises(RuntimeError, match="still keeps its alerts"):
        await asyncio.to_thread(move_file, database, "default", file)
    await old.give_back()
    assert await asyncio.to_thread(move_file, database, "default", file)


# --- the whole app -------------------------------------------------------------------------------


@pytest.fixture
def database_url(postgres_as_app: str) -> str:
    return postgres_as_app


async def test_the_app_keeps_alerts_in_the_main_database(
    connect: Connect, tmp_path: Path, owner: AsyncEngine
) -> None:
    async with connect(live_sample_ticks_per_second=2000, auto_migrate=False) as client:
        made = (await call(client, "create_alert", **ALERT))["alert"]
        found = await message(client)
        assert await call(client, "mark_notifications_read", notification_ids=[found["id"]]) == {
            "changed": 1
        }
        services = (await client.get("/api/v1/services")).json()["services"]
        (status,) = [s for s in services if s["name"] == "monitoring"]
        assert status["health"] == "ok", status["detail"]
        copied = files(await client.post("/api/v1/admin/export", json={}))
        assert [row["rule_id"] for row in copied["alerts/rules.json"]] == [made["id"]]
        assert [row["title"] for row in copied["alerts/messages.json"]] == [found["title"]]
        assert copied["alerts/inbox.json"][0]["read_at"].startswith("20")
        assert [row["channel"] for row in copied["alerts/deliveries.json"]] == ["in_app"]
    assert not await asyncio.to_thread(lambda: list(tmp_path.rglob("monitoring*.db*")))
    assert await run(owner, "SELECT rule_id FROM alert_rules") == made["id"]
    async with connect(auto_migrate=False) as client:  # a restart
        assert (await call(client, "list_alerts"))["alerts"][0]["id"] == made["id"]
        assert (await call(client, "list_notifications"))["unread"] == 0


async def test_opening_a_home_moves_the_file(postgres_as_app: str, tmp_path: Path) -> None:
    file = tmp_path / "monitoring.db"

    def check() -> None:
        _fill(file)
        home = DatabaseHome(postgres_as_app, file)
        try:
            storage, _ = home.open("default")
            assert len(service(storage).alerts.list()) == 2
        finally:
            home.close()

    await asyncio.to_thread(check)


async def test_the_evening_check_fires_for_its_own_organisation_only(
    postgres_as_app: str, tmp_path: Path
) -> None:
    """The worker has no turn: it saves what fired, beside the process that sends it."""
    calendar = HarnessCalendar(SessionCalendar())
    day = date(2026, 12, 22)
    evening = ManualClock(datetime(2026, 12, 22, 13, tzinfo=UTC))
    level = {"kind": "price_level", "side": "crossing_up", "level": 100}
    made = {"name": "Mine", "instrument_id": "NSE:TESTCO", "trigger": level}

    def fired(home: alert_storage.Home, organisation: str) -> int:
        storage = home.on_closes(organisation)
        assert storage is not None
        with DayCheck(storage, calendar, evening, day) as check:
            assert len(check.instruments()) == (organisation == "aaa")
            price, before = Decimal(101), Decimal(99)
            return len(check.check("NSE:TESTCO", price, source="test", prev_close=before))

    home = await asyncio.to_thread(open_home, postgres_as_app, tmp_path / "monitoring.db")
    try:
        storage = await asyncio.to_thread(home.on_closes, "aaa")
        assert storage is not None
        morning = ManualClock(datetime(2026, 12, 22, 4, tzinfo=UTC))
        store = AlertStore(storage, morning, AuditLog(storage, morning))
        await asyncio.to_thread(store.create, AlertSpec.model_validate(made), "test")
        assert await asyncio.to_thread(fired, home, "bbb") == 0
        assert await asyncio.to_thread(fired, home, "aaa") == 1
        assert await asyncio.to_thread(store.list, status="active") == ()
    finally:
        await asyncio.to_thread(home.close)
