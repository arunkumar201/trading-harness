"""Events, the outbox, the audit chain, the start and what happens without a database."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from api_support import LAST_SESSION, PROVIDER, Client, Connect, database_down, until
from harness.events import parse
from harness.tools import ToolError
from harness_api import audit as audit_module
from harness_api.audit import verify
from harness_api.bus import RedisBus
from harness_api.core.relay import OutboxRelay
from harness_api.db import (
    AuditHeadRow,
    AuditRow,
    Base,
    DomainEventRow,
    OutboxRow,
    PaperAccountRow,
    create_engine,
    create_sessions,
    in_the_models,
    migrate,
)
from harness_api.paper import PaperService
from harness_research import metadata as research_metadata
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisDown
from sqlalchemy import Connection, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2}
ORDERS = "/api/v1/paper/orders"


async def rows(client: Client, table: Any) -> list[Any]:
    async with client.services.sessions() as session:
        return list((await session.scalars(select(table).order_by(table.seq))).all())


async def test_one_change_writes_everything_together(connect: Connect) -> None:
    async with connect(code_version="abc123") as client:
        reply = await client.post(ORDERS, json=ORDER, headers={"X-Request-ID": "trace-0001"})
        assert reply.headers["x-request-id"] == "trace-0001"
        events = await rows(client, DomainEventRow)
        assert [e.type for e in events] == ["OrderAccepted"]
        assert {e.trace_id for e in events} == {"trace-0001"}
        waiting = await rows(client, OutboxRow)
        assert [o.event_id for o in waiting] == [e.id for e in events]
        assert all(o.published_at is None for o in waiting)
        (row,) = await rows(client, AuditRow)
        assert (row.actor, row.action, row.trace_id) == ("local", "order.place", "trace-0001")
        assert (row.code_version, row.limits_version) == ("abc123", 1)
        after = json.loads(row.after)
        assert after["orders"][0]["id"] == reply.json()["id"] and row.before is None

        halt = {"state": "HALTED", "reason": "Lunch"}
        await client.post("/api/v1/paper/trading-state", json=halt)
        row = (await rows(client, AuditRow))[-1]
        assert (row.action, row.reason) == ("trading.halted", "Lunch")
        assert json.loads(row.before)["trading_state"] == "ACTIVE"
        assert json.loads(row.after)["trading_state"] == "HALTED"


@pytest.mark.parametrize("step", ["_save", "_record", "_write_audit"])
async def test_a_failure_at_any_step_leaves_nothing(
    client: Client, monkeypatch: Any, step: str
) -> None:
    async def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("stopped here")

    with monkeypatch.context() as patch:
        patch.setattr(PaperService, step, broken)
        assert (await client.post(ORDERS, json=ORDER)).status_code == 500
    for table in (DomainEventRow, OutboxRow, AuditRow):
        assert await rows(client, table) == []
    async with client.services.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(PaperAccountRow)) == 0
    assert (await client.post(ORDERS, json=ORDER)).json()["status"] == "OPEN"


# --- audit ------------------------------------------------------------------------------------


async def _drop_triggers(client: Client) -> None:
    async with client.services.sessions.begin() as session:
        if session.get_bind().dialect.name == "postgresql":
            await session.execute(text("DROP TRIGGER audit_log_append_only ON audit_log"))
        else:
            await session.execute(text("DROP TRIGGER audit_log_no_update"))
            await session.execute(text("DROP TRIGGER audit_log_no_delete"))


async def _five_rows(client: Client) -> None:
    for _ in range(5):
        await client.post(ORDERS, json=ORDER)
    check = await verify(client.services.sessions)
    assert check.ok and check.rows == 5


@pytest.mark.parametrize(
    ("change", "row"),
    [
        ("UPDATE audit_log SET actor = 'nobody' WHERE seq = 3", 3),
        ("UPDATE audit_log SET reason = 'x' WHERE seq = 1", 1),
        ("UPDATE audit_log SET after = '{}' WHERE seq = 5", 5),
        ("DELETE FROM audit_log WHERE seq = 2", 2),
        ("DELETE FROM audit_log WHERE seq = 5", 5),
    ],
)
async def test_a_changed_audit_row_is_found(client: Client, change: str, row: int) -> None:
    await _five_rows(client)
    async with client.services.sessions() as session:
        with pytest.raises(DBAPIError, match="append-only"):
            await session.execute(text(change))
    await _drop_triggers(client)
    async with client.services.sessions.begin() as session:
        await session.execute(text(change))
    check = await verify(client.services.sessions)
    assert not check.ok and check.broken_at == row


async def test_a_rehashed_row_still_breaks_the_chain(client: Client) -> None:
    """Someone who also recomputes that row's own hash is caught at the next one."""
    await _five_rows(client)
    await _drop_triggers(client)
    row = (await rows(client, AuditRow))[1]
    values = {name: getattr(row, name) for name in audit_module._FIELDS} | {"actor": "nobody"}
    forged = audit_module._hash(row.previous_hash, values)
    async with client.services.sessions.begin() as session:
        await session.execute(
            update(AuditRow).where(AuditRow.seq == 2).values(actor="nobody", hash=forged)
        )
    assert (await verify(client.services.sessions)).broken_at == 3


async def _forge(client: Client, seq: int, *, correct_hash: bool) -> None:
    """Put a row in without the app. A correct hash is easy: it needs no secret."""
    async with client.services.sessions.begin() as session:
        previous = await session.scalar(select(AuditRow.hash).where(AuditRow.seq == seq - 1))
        values = dict.fromkeys(audit_module._FIELDS) | {
            "seq": seq,
            "at": datetime.now(UTC),
            "actor": "nobody",
            "action": "order.place",
            "code_version": "x",
        }
        previous = previous or audit_module.GENESIS
        digest = audit_module._hash(previous, values) if correct_hash else "f" * 64
        await session.execute(
            insert(AuditRow).values(**values, previous_hash=previous, hash=digest)
        )


@pytest.mark.parametrize(
    ("seq", "correct_hash", "broken"),
    [
        (3, False, 3),
        (3, True, 4),  # it fits the row before it, so the next one gives it away
        (0, True, 0),
        (6, True, 6),
        (9, False, 9),
    ],
)
async def test_an_inserted_audit_row_is_found(
    client: Client, seq: int, correct_hash: bool, broken: int
) -> None:
    await _five_rows(client)
    if seq == 3:  # make room, as someone hiding it would
        await _drop_triggers(client)
        async with client.services.sessions.begin() as session:
            for change in ("seq = seq + 100 WHERE seq >= 3", "seq = seq - 99 WHERE seq > 100"):
                await session.execute(text(f"UPDATE audit_log SET {change}"))  # noqa: S608
            await session.execute(text("UPDATE audit_head SET seq = 6"))
    await _forge(client, seq, correct_hash=correct_hash)
    assert (await verify(client.services.sessions)).broken_at == broken


@pytest.mark.parametrize(
    ("change", "broken"),
    [
        ("UPDATE audit_head SET hash = 'x'", 5),
        ("UPDATE audit_head SET seq = 7", 6),
        ("DELETE FROM audit_head", None),
    ],
)
async def test_a_changed_head_is_found(client: Client, change: str, broken: int | None) -> None:
    await _five_rows(client)
    async with client.services.sessions.begin() as session:
        await session.execute(text(change))
    check = await verify(client.services.sessions)
    assert not check.ok and check.broken_at == broken


async def test_the_verify_command_prints_the_first_bad_row(
    client: Client, database_url: str, monkeypatch: Any, capsys: Any
) -> None:
    await _five_rows(client)
    monkeypatch.setenv("DATABASE_URL", database_url)
    assert await audit_module._main() == 0
    assert "ok: 5 rows fit" in capsys.readouterr().out
    await _drop_triggers(client)
    async with client.services.sessions.begin() as session:
        await session.execute(text("DELETE FROM audit_log WHERE seq = 4"))
    assert await audit_module._main() == 1
    assert "Row 4 is missing" in capsys.readouterr().out


async def test_a_row_says_what_it_is_about(connect: Connect) -> None:
    async with connect(harness_password="a long password") as client:
        client.headers["origin"] = "http://localhost"
        await client.post("/api/v1/session", json={"password": "a long password"})
        await client.post(ORDERS, json=ORDER)
        draft = await client.services.paper.drafts.create(
            {"ticket": ORDER, "estimated_value": 1, "estimated_charges": 1}
        )
        login, order, drafted = await rows(client, AuditRow)
        assert login.target == json.loads(login.after)["session"]
        assert order.target == client.services.paper.account_id
        assert drafted.target == draft["id"]
        await _drop_triggers(client)
        async with client.services.sessions.begin() as session:
            await session.execute(text("UPDATE audit_log SET target = 'other' WHERE seq = 2"))
        assert (await verify(client.services.sessions)).broken_at == 2


async def test_rows_from_before_the_target_still_fit(database_url: str) -> None:
    engine = create_engine(database_url)
    await migrate(engine, "0006")
    sessions = create_sessions(engine)
    # Worked out with the code from before the target.
    # pragma: allowlist nextline secret
    old_hash = "ae602ffd4d8c66bda2b95551956384545daac04a3889847e6cbe546f4083bcce"
    async with sessions.begin() as session:
        await session.execute(
            insert(AuditRow).values(
                seq=1,
                at=datetime(2026, 12, 18, 11, tzinfo=UTC),
                actor="local",
                action="order.place",
                after='{"a":1}',
                limits_version=1,
                code_version="old",
                previous_hash=audit_module.GENESIS,
                hash=old_hash,
            )
        )
        await session.execute(update(AuditHeadRow).values(seq=1, hash=old_hash))
    await migrate(engine)
    async with sessions.begin() as session:
        await audit_module.Audit("new").add(session, "order.place", target="account")
    check = await verify(sessions)
    assert check.ok and check.rows == 2
    await engine.dispose()


async def test_parallel_changes_keep_one_chain(client: Client) -> None:
    await asyncio.gather(
        *(client.post(ORDERS, json=ORDER) for _ in range(10)),
        *(
            client.services.paper.drafts.create(
                {"ticket": ORDER, "estimated_value": 1, "estimated_charges": 1}
            )
            for _ in range(10)
        ),
    )
    check = await verify(client.services.sessions)
    assert check.ok and check.rows == 20


# --- outbox -----------------------------------------------------------------------------------


async def sent_events(redis: Redis) -> list[Any]:
    return [parse(fields[b"data"]) for _, fields in await redis.xrange("harness:bus:orders")]


@pytest.mark.integration
async def test_the_relay_publishes_after_the_commit(connect: Connect, redis_server: Any) -> None:
    async with connect(redis_url=redis_server.url) as client:
        await client.post(ORDERS, json=ORDER)
        await client.next_session()
        ids = [e.id for e in await rows(client, DomainEventRow)]
        redis = Redis.from_url(redis_server.url)

        async def all_marked() -> bool:
            return all(o.published_at for o in await rows(client, OutboxRow))

        await until(all_marked)
        sent = await sent_events(redis)
        assert [str(event.event_id) for event in sent] == ids
        assert [event.sequence for event in sent] == [1, 2, 3]
        assert sent[-1].type == "order.filled.v1"
        # The limits are shared through Redis as well.
        assert await client.services.cache.hit("a", 60) == 1
        assert await client.services.cache.hit("a", 60) == 2
        await redis.aclose()


@pytest.mark.integration
async def test_an_event_is_sent_again_if_marking_it_failed(
    client: Client, redis_server: Any, monkeypatch: Any
) -> None:
    await client.post(ORDERS, json=ORDER)
    await client.post(ORDERS, json=ORDER)
    redis = Redis.from_url(redis_server.url)
    relay = OutboxRelay(client.services.sessions, RedisBus.from_url(redis_server.url))

    class Stopped(Exception):
        pass

    def stop(*_: Any) -> None:
        raise Stopped

    with monkeypatch.context() as patch:
        patch.setattr("harness_api.core.relay.update", stop)
        with pytest.raises(Stopped):
            await relay.publish()
    assert await relay.publish() == 2
    assert await relay.publish() == 0
    sent = [event.event_id for event in await sent_events(redis)]
    assert len(sent) == 4 and sent[:2] == sent[2:]
    await redis.aclose()
    await relay.close()


async def test_nothing_is_marked_when_redis_is_lost(client: Client) -> None:
    await client.post(ORDERS, json=ORDER)
    relay = OutboxRelay(client.services.sessions, RedisBus.from_url("redis://127.0.0.1:1/0"))
    with pytest.raises(RedisDown):
        await relay.publish()
    assert all(o.published_at is None for o in await rows(client, OutboxRow))
    await relay.close()


# --- the start --------------------------------------------------------------------------------


async def test_books_that_differ_stop_trading(connect: Connect) -> None:
    async with connect() as client:
        await client.post(ORDERS, json=ORDER)
        async with client.services.sessions.begin() as session:
            row = (await session.scalars(select(PaperAccountRow))).one()
            row.state = {**row.state, "cash": "5000000.00"}
    async with connect() as client:
        ready = await client.get("/readyz")
        assert ready.status_code == 200 and ready.json()["status"] == "degraded"
        assert ready.json()["checks"]["books"] == "differences"
        assert "books don't match" in ready.json()["detail"]
        services = (await client.get("/api/v1/services")).json()
        assert services["trading"]["state"] == "HALTED"
        assert any("cash" in d for d in services["trading"]["differences"])
        paper = next(s for s in services["services"] if s["name"] == "paper")
        assert paper["health"] == "degraded" and "books don't match" in paper["detail"]
        order = (await client.post(ORDERS, json=ORDER)).json()
        assert order["reason_code"] == "TRADING_HALTED" and "books" in order["reason"]
        go = {"state": "ACTIVE", "reason": "I insist"}
        reply = await client.post("/api/v1/paper/trading-state", json=go)
        assert reply.status_code == 409 and "books" in reply.json()["error"]["message"]
        assert (await client.get("/api/v1/market/overview")).status_code == 200
        halted = [r for r in await rows(client, AuditRow) if r.action == "account.recover"]
        assert len(halted) == 1 and halted[0].actor == "system"


async def test_readiness_tells_no_stranger_why_trading_stopped(connect: Connect) -> None:
    async with connect() as client:
        await client.post(ORDERS, json=ORDER)
        stop = {"engaged": True, "reason": "Asha is away until Monday"}
        await client.post("/api/v1/paper/kill-switch", json=stop)
        async with client.services.sessions.begin() as session:
            row = (await session.scalars(select(PaperAccountRow))).one()
            row.state = {**row.state, "cash": "5000000.00"}
    async with connect() as client:
        ready = await client.get("/readyz")
        assert ready.json()["checks"]["books"] == "differences"
        assert ready.json()["detail"] == (
            "The books don't match, so paper trading is stopped. Sign in to see more."
        )
        inside = (await client.get("/api/v1/services")).json()["trading"]
        assert inside["reason"] not in ready.text


async def test_a_state_that_cannot_be_read_stops_trading(connect: Connect) -> None:
    async with connect() as client:
        await client.post(ORDERS, json=ORDER)
        async with client.services.sessions.begin() as session:
            await session.execute(update(PaperAccountRow).values(state={"version": 99}))
    async with connect() as client:
        assert (await client.get("/readyz")).json()["checks"]["books"] == "unreadable"
        assert (await client.post(ORDERS, json=ORDER)).status_code == 503
        assert (await client.get("/api/v1/services")).json()["trading"]["state"] == "HALTED"


async def test_a_person_can_stop_and_the_stop_survives(connect: Connect) -> None:
    async with connect() as client:
        await client.post(ORDERS, json=ORDER)
        await client.post("/api/v1/paper/kill-switch", json={"engaged": True, "reason": "Stop"})
    async with connect() as client:
        trading = (await client.get("/api/v1/services")).json()["trading"]
        assert trading == {"state": "HALTED", "reason": "Stop", "books": "ok", "differences": []}
        assert (await client.get("/readyz")).json()["status"] == "ok"


class OnTheLastSession(date):
    """The sample prices end on a fixed day, and the market reads as stale some days after it."""

    @classmethod
    def today(cls) -> date:
        return LAST_SESSION


async def test_without_a_database_only_prices_work(client: Client, monkeypatch: Any) -> None:
    monkeypatch.setattr("harness.connectors.date", OnTheLastSession)
    placed = (await client.post(ORDERS, json=ORDER)).json()
    with database_down(client.services):
        for path in ("market/overview", "market/instruments", "market/bars/ZELQORA"):
            assert (await client.get(f"/api/v1/{path}")).status_code == 200
        refused = await client.post(ORDERS, json=ORDER)
        assert (refused.status_code, refused.json()["error"]["code"]) == (503, "unavailable")
        assert "Paper orders are refused" in refused.json()["error"]["message"]
        assert (await client.delete(f"{ORDERS}/{placed['id']}")).status_code == 503
        ready = await client.get("/readyz")
        assert ready.status_code == 503 and ready.json()["checks"]["books"] == "unknown"
        body = (await client.get("/api/v1/services")).json()
        assert body["trading"]["state"] == "HALTED"
        health = {s["name"]: s["health"] for s in body["services"]}
        assert health["paper"] == "down" and health["market"] == "ok"
        chat = await client.post("/api/v1/chat", json={"message": "/buy ZELQORA 1"})
        assert "event: error" in chat.text and "database" in chat.text
    account = (await client.get("/api/v1/paper/account")).json()
    assert len(account["orders"]) == 1


async def test_a_start_without_a_database_recovers(connect: Connect, monkeypatch: Any) -> None:
    from sqlalchemy.exc import OperationalError

    monkeypatch.setattr("harness_api.services._RETRY_SECONDS", 0.05)
    down = True

    async def maybe(engine: Any) -> None:
        if down:
            raise OperationalError("connect", None, OSError("refused"))
        await migrate(engine)

    monkeypatch.setattr("harness_api.services.migrate", maybe)
    async with connect() as client:
        assert (await client.get("/api/v1/market/overview")).status_code == 200
        assert (await client.get("/api/v1/services")).json()["trading"]["books"] == "pending"
        reply = await client.post(ORDERS, json=ORDER)
        assert reply.status_code == 503 and "being checked" in reply.json()["error"]["message"]
        down = False

        async def is_ready() -> bool:
            return bool((await client.get("/readyz")).json()["status"] == "ok")

        await until(is_ready)
        assert (await client.post(ORDERS, json=ORDER)).json()["status"] == "OPEN"


# --- migration --------------------------------------------------------------------------------

_OLD_STATE = {
    "version": 1, "synthetic": True, "starting_cash": "1000000.00", "cash": "999777.40",
    "session": "2026-12-18", "day_start_equity": "1000000.00", "realised": "0.00",
    "charges": "2.00", "costs": "zerodha", "slippage_bps": "5.00",
    "limits": {"max_order_value": 200000.0, "max_position_pct": 25.0, "max_open_positions": 10,
               "max_daily_loss": 30000.0},
    "kill_switch": {"engaged": False, "reason": None},
    "positions": {"ZELQORA": {"quantity": 2, "cost": "220.60", "last_price": "110.30",
                              "bought_this_session": 2}},
    "orders": [{"id": "paper-aaaaaaaaaaaa", "symbol": "ZELQORA", "side": "BUY", "quantity": 2,
                "order_type": "MARKET", "price": None, "trigger_price": None,
                "client_order_id": None, "placed_at": "2026-12-18T11:00:00+00:00",
                "status": "COMPLETE", "triggered": False, "average_price": "110.30",
                "charges": "2.00", "reason": None}],
}  # fmt: skip


async def test_migration_from_0001_keeps_the_data(connect: Connect, database_url: str) -> None:
    engine = create_engine(database_url)
    await migrate(engine, "0001")
    state = json.dumps(_OLD_STATE)
    order = json.dumps(_OLD_STATE["orders"][0])  # type: ignore[index]
    json_type = "::jsonb" if engine.dialect.name == "postgresql" else ""
    when = "'2026-12-18 11:00:00+00:00'" if json_type else "'2026-12-18 11:00:00.000000'"
    async with engine.begin() as connection:
        for statement in (
            f"INSERT INTO conversations VALUES ('c1', 'Old chat', {when}, {when})",  # noqa: S608
            "INSERT INTO messages (id, conversation_id, role, content, tool_calls, created_at) "  # noqa: S608
            f"VALUES ('m1', 'c1', 'user', 'hello', '[]', {when})",
            f"INSERT INTO paper_accounts VALUES ('default-synthetic', 7, '{state}', {when})",  # noqa: S608
            "INSERT INTO paper_orders VALUES ('default-synthetic', 'paper-aaaaaaaaaaaa', "  # noqa: S608
            f"'ZELQORA', 'BUY', 2, 'COMPLETE', '2026-12-18T11:00:00+00:00', '{order}')",
        ):
            await connection.exec_driver_sql(statement)
    await migrate(engine)

    def differences(connection: Connection) -> list[Any]:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "include_name": in_the_models}
        )
        return list(compare_metadata(context, [Base.metadata, research_metadata]))

    async with engine.connect() as connection:
        assert await connection.run_sync(differences) == []
    async with create_sessions(engine)() as session:
        head = (await session.scalars(select(AuditHeadRow))).one()
        assert (head.seq, head.hash) == (0, audit_module.GENESIS)
    await engine.dispose()

    async with connect() as client:
        assert (await client.get("/readyz")).json()["checks"]["books"] == "ok"
        chat = (await client.get("/api/v1/chat/conversations/c1")).json()
        assert [m["content"] for m in chat["messages"]] == ["hello"]
        account = (await client.get("/api/v1/paper/account")).json()
        assert (account["cash"], account["trading_state"]) == ("999777.40", "ACTIVE")
        assert account["orders"][0]["id"] == "paper-aaaaaaaaaaaa"
        assert (await client.post(ORDERS, json=ORDER)).json()["status"] == "OPEN"
        assert (await verify(client.services.sessions)).ok
        assert client.services.provider is PROVIDER


async def test_the_kill_switch_works_when_prices_are_down(client: Client, monkeypatch: Any) -> None:
    await client.post(ORDERS, json=ORDER)

    def down(*_: Any, **__: Any) -> None:
        raise ToolError("The price source is down.")

    # Not last_session: the test clock follows it.
    for read in ("bars", "panel", "raw_closes", "share_actions", "instruments", "meta"):
        monkeypatch.setattr(PROVIDER, read, down)
    stop = {"engaged": True, "reason": "Prices are gone"}
    reply = await client.post("/api/v1/paper/kill-switch", json=stop)
    assert reply.status_code == 200, reply.text
    assert reply.json()["kill_switch"] == {"engaged": True, "reason": "Prices are gone"}
    assert [o["status"] for o in reply.json()["orders"]] == ["CANCELLED"]


async def test_a_timeout_after_the_commit_is_reported_as_unknown(
    client: Client, monkeypatch: Any
) -> None:
    commit = AsyncSession.commit

    async def commit_then_hang(session: AsyncSession) -> None:
        await commit(session)
        await asyncio.sleep(5)

    with monkeypatch.context() as patch:
        patch.setattr("harness_api.paper._TIMEOUT", 0.5)
        patch.setattr(AsyncSession, "commit", commit_then_hang)
        reply = await client.post(ORDERS, json=ORDER)
    assert (reply.status_code, reply.json()["error"]["code"]) == (503, "outcome_unknown")
    assert "Check the account" in reply.json()["error"]["message"]
    assert len((await client.get("/api/v1/paper/account")).json()["orders"]) == 1


async def test_a_commit_that_breaks_is_reported_as_unknown(
    client: Client, monkeypatch: Any
) -> None:
    async def broken(_: AsyncSession) -> None:
        raise OperationalError("commit", None, OSError("connection lost"))

    with monkeypatch.context() as patch:
        patch.setattr(AsyncSession, "commit", broken)
        reply = await client.post(ORDERS, json=ORDER)
    assert (reply.status_code, reply.json()["error"]["code"]) == (503, "outcome_unknown")


async def test_a_timeout_before_the_save_says_nothing_was_saved(
    client: Client, monkeypatch: Any
) -> None:
    async def slow(*_: Any) -> None:
        await asyncio.sleep(5)

    with monkeypatch.context() as patch:
        patch.setattr("harness_api.paper._TIMEOUT", 0.5)
        patch.setattr(PaperService, "_save", slow)
        reply = await client.post(ORDERS, json=ORDER)
    assert (reply.status_code, reply.json()["error"]["code"]) == (503, "unavailable")
    assert "Nothing was changed" in reply.json()["error"]["message"]
    assert (await client.get("/api/v1/paper/account")).json()["orders"] == []


async def test_a_commit_that_breaks_at_start_is_left_to_the_retry(
    client: Client, monkeypatch: Any
) -> None:
    await client.post(ORDERS, json=ORDER)
    async with client.services.sessions.begin() as session:
        row = (await session.scalars(select(PaperAccountRow))).one()
        row.state = {**row.state, "cash": "5000000.00"}  # so that the start has to save a halt

    async def broken(_: AsyncSession) -> None:
        raise OperationalError("commit", None, OSError("connection lost"))

    client.services.paper._saved = None
    with monkeypatch.context() as patch:
        patch.setattr(AsyncSession, "commit", broken)
        with pytest.raises(OperationalError):
            await client.services.paper.recover()
