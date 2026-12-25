from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from api_support import PROVIDER, Client, Connect
from harness.market import SyntheticProvider
from harness.paper import OrderTicket
from harness.testing import SessionClock
from harness_api.audit import Audit
from harness_api.cache import ComputedCache, RedisCache
from harness_api.db import (
    Base,
    PaperAccountRow,
    PaperOrderRow,
    alembic_config,
    create_engine,
    create_sessions,
    downgrade,
    in_the_models,
    migrate,
)
from harness_api.paper import PaperService
from harness_research import metadata as research_metadata
from sqlalchemy import Connection, event, func, inspect, select

TICKET = OrderTicket(symbol="ZELQORA", side="BUY", quantity=1)


async def test_migrations_match_the_models(database_url: str) -> None:
    engine = create_engine(database_url)
    await migrate(engine)
    await migrate(engine)  # running it again changes nothing

    def differences(connection: Connection) -> list[Any]:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "include_name": in_the_models}
        )
        return list(compare_metadata(context, [Base.metadata, research_metadata]))

    async with engine.connect() as connection:
        assert await connection.run_sync(differences) == []
    await downgrade(engine)
    async with engine.connect() as connection:
        left = await connection.run_sync(lambda c: inspect(c).get_table_names())
    assert left == ["alembic_version"]
    await engine.dispose()


async def test_a_migration_that_stops_half_way_can_run_again(database_url: str) -> None:
    engine = create_engine(database_url)
    await migrate(engine, "0001")

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def stop(_c: Any, _cursor: Any, statement: str, *_: Any) -> None:
        if "CREATE TABLE login_sessions" in statement:
            raise RuntimeError("power cut")

    try:
        with pytest.raises(RuntimeError, match="power cut"):
            await migrate(engine)
        event.remove(engine.sync_engine, "before_cursor_execute", stop)
        async with engine.connect() as connection:
            tables = await connection.run_sync(lambda c: inspect(c).get_table_names())
        assert "order_drafts" not in tables  # made just before the stop
        await migrate(engine)
    finally:
        await engine.dispose()


def test_the_migrations_are_one_line() -> None:
    scripts = ScriptDirectory.from_config(alembic_config())
    assert scripts.get_heads() == ["0140"]
    assert not [one.revision for one in scripts.walk_revisions() if one.is_merge_point]


@pytest.mark.parametrize("released", ["0018", "0026", "0101"])
async def test_a_database_from_before_the_integrations_gets_them(
    database_url: str, released: str
) -> None:
    """0018 and 0101 were released on main, and 0026 was the newest before the integrations came in
    as 0080."""
    engine = create_engine(database_url)
    await migrate(engine, released)
    await migrate(engine)
    async with engine.connect() as connection:
        tables = await connection.run_sync(lambda c: inspect(c).get_table_names())
    await engine.dispose()
    assert {"integrations", "watchlists", "macro_values", "ai_usage"} <= set(tables)


@pytest.mark.parametrize("_round", range(5))  # it takes some luck to make them collide
async def test_processes_that_start_together_migrate_once(database_url: str, _round: int) -> None:
    engines = [create_engine(database_url) for _ in range(4)]
    done = await asyncio.gather(*(migrate(engine) for engine in engines), return_exceptions=True)
    for engine in engines:
        await engine.dispose()
    assert done == [None] * 4


async def test_everything_survives_a_restart(connect: Connect) -> None:
    async with connect() as client:
        order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 4}
        await client.post("/api/v1/paper/orders", json=order)
        await client.next_session()
        await client.post("/api/v1/paper/kill-switch", json={"engaged": True, "reason": "Stop"})
        await client.post("/api/v1/research/backtests", json={})
        await client.ask("/help")
        before = await _everything(client)
    async with connect() as client:
        assert await _everything(client) == before
        assert before[0]["kill_switch"]["engaged"] is True
        assert before[0]["positions"][0]["quantity"] == 4


async def _everything(client: Client) -> list[Any]:
    paths = ("paper/account", "research/backtests", "chat/conversations")
    return [(await client.get(f"/api/v1/{path}")).json() for path in paths]


async def test_concurrent_orders_all_count(client: Client) -> None:
    order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}
    replies = await asyncio.gather(
        *(client.post("/api/v1/paper/orders", json=order) for _ in range(25))
    )
    assert {r.json()["status"] for r in replies} == {"OPEN"}
    account = await client.next_session()
    assert account["positions"][0]["quantity"] == 25
    assert len({o["id"] for o in account["orders"]}) == 25
    spent = sum(Decimal(o["average_price"]) + Decimal(o["charges"]) for o in account["orders"])
    assert Decimal(account["starting_cash"]) - Decimal(account["cash"]) == spent


async def test_two_processes_share_one_account(database_url: str) -> None:
    """Two services with their own engines stand in for two server processes."""
    engines = [create_engine(database_url) for _ in range(2)]
    await migrate(engines[0])
    clock = SessionClock(PROVIDER)
    services = [
        PaperService(create_sessions(engine), PROVIDER, Audit("test"), clock=clock)
        for engine in engines
    ]
    for service in services:
        await service.recover()
    await asyncio.gather(*(services[i % 2].place(TICKET) for i in range(12)))
    PROVIDER.next_session()
    for service in services:
        assert (await service.snapshot()).positions[0].quantity == 12
    async with create_sessions(engines[0])() as session:
        assert await session.scalar(select(func.count()).select_from(PaperOrderRow)) == 12
        assert await session.scalar(select(PaperAccountRow.version)) == 13  # 12 orders, 1 fill
    for engine in engines:
        await engine.dispose()


async def test_a_failed_save_changes_nothing(client: Client, monkeypatch: Any) -> None:
    paper = client.services.paper

    async def broken(*_: Any) -> bool:
        raise RuntimeError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(PaperService, "_save", broken)
        ticket = TICKET.model_dump(exclude_none=True)
        reply = await client.post("/api/v1/paper/orders", json=ticket)
        assert reply.status_code == 500
    assert (await paper.snapshot()).orders == []


async def test_order_copy_follows_a_new_session(database_url: str) -> None:
    """A waiting order that fills on a later session is updated in both places."""
    engine = create_engine(database_url)
    await migrate(engine)
    sessions = create_sessions(engine)
    friday = SyntheticProvider(end=date(2026, 12, 11))
    low = min(b.close for b in PROVIDER.bars("ZELQORA", start=date(2026, 12, 12))[0])
    price = max(low, 0.05)
    ticket = OrderTicket(symbol="ZELQORA", side="BUY", quantity=1, order_type="LIMIT", price=price)
    audit = Audit("test")
    before = PaperService(sessions, friday, audit, clock=SessionClock(friday))
    await before.recover()
    placed = await before.place(ticket)
    assert placed.status == "OPEN"
    later = PaperService(sessions, PROVIDER, audit, clock=SessionClock(PROVIDER))
    await later.recover()
    after = await later.snapshot()
    assert after.orders[0].status == "COMPLETE"
    async with sessions() as session:
        assert (await session.scalars(select(PaperOrderRow.status))).all() == ["COMPLETE"]
    await engine.dispose()


async def test_redis_cache_falls_back_to_memory() -> None:
    cache = RedisCache.from_url("redis://127.0.0.1:1/0")
    await cache.set("a", b"1", 60)
    assert await cache.get("a") == b"1" and await cache.state() == "down"
    await cache.close()


async def test_computed_cache_shares_work_and_forgets_failures() -> None:
    runs = 0

    def work() -> bytes:
        nonlocal runs
        runs += 1
        if runs == 1:
            raise ValueError("first time fails")
        return b"ok"

    cache = ComputedCache(60)
    first = await asyncio.gather(*(cache.get("k", work) for _ in range(5)), return_exceptions=True)
    assert all(isinstance(r, ValueError) for r in first)
    assert await asyncio.gather(*(cache.get("k", work) for _ in range(5))) == [b"ok"] * 5
    assert runs == 2
