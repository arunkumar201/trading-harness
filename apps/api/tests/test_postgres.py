"""What only PostgreSQL can show: roles and their rights, append-only tables and partitions.

uv run --all-packages pytest apps/api -m integration
"""

# ruff: noqa: S608 - only our own constants go into the SQL here
from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from api_support import LAST_SESSION, PROVIDER, Client, ScriptedModel, Step, make_provider, until
from harness.calendar import IST
from harness.testing import SessionClock
from harness_analysis.leads import LeadDay
from harness_api.app import create_app
from harness_api.audit import Audit, read_page, verify
from harness_api.auth.two_step import code_at
from harness_api.context import FIRST_ORGANISATION
from harness_api.db import create_engine, create_sessions, downgrade, migrate
from harness_api.integrations.switches import Switches
from harness_api.organisations import Organisations
from harness_api.services import Overrides, build_services
from harness_api.settings import Settings
from harness_api.tenancy import SHARED
from harness_api.worker.jobs import goal_jobs
from harness_api.worker.jobs.idea_desk import idea_desk
from harness_api.worker.queue import JobQueue
from harness_api.worker.runner import JobRunner
from harness_api.worker.scheduler import Scheduler
from harness_api.world_events import EventStore, Wanted
from harness_api.worldmonitor.normalise import Event
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from test_idea_desk import lead

pytestmark = pytest.mark.integration

ROLES = ("harness_core", "harness_api", "harness_worker")
APPEND_ONLY = ("order_events", "ledger_lines", "audit_log", "forecasts")
NOW = "'2026-12-23 04:00+00'"
SAMPLE = f"""
    INSERT INTO accounts VALUES ('a', 'Paper', {NOW});
    INSERT INTO orders VALUES
        ('o', 'a', 'key', 'NSE:ZELQORA', 'BUY', 'MARKET', 4, NULL, NULL, 'FILLED', 4, {NOW}, {NOW});
    INSERT INTO order_events VALUES ('o', 1, 'e1', 'accepted', '{{}}', NULL, {NOW});
    INSERT INTO fills VALUES ('f', 'o', 4, 10.0525, 1.2, {NOW});
    INSERT INTO ledger_entries VALUES
        ('l', 'a', 1, 'FILL', '2026-12-23', 'f', NULL, 0, NULL, NULL, {NOW});
    INSERT INTO ledger_lines VALUES ('l', 'position:ZELQORA', 40.21);
    INSERT INTO ledger_lines VALUES ('l', 'charges', 1.2);
    INSERT INTO ledger_lines VALUES ('l', 'cash', -41.41);
"""
BAR = "INSERT INTO bars VALUES ('NSE:ZELQORA', '1d', 'test', '{}', 1, 2, 0.5, 1.5, 100)"

# One of each for the organisation called ORG.
RECORDS = f"""
    INSERT INTO users (id, name, role, password_hash, created_at, organisation_id)
        VALUES ('user-ORG', 'asha', 'admin', 'x', {NOW}, 'ORG');
    INSERT INTO conversations (id, title, created_at, updated_at, organisation_id)
        VALUES ('chat-ORG', 'A chat', {NOW}, {NOW}, 'ORG');
    INSERT INTO messages
        (id, conversation_id, role, content, tool_calls, created_at, organisation_id)
        VALUES ('m-ORG', 'chat-ORG', 'user', 'hi', '[]', {NOW}, 'ORG');
    INSERT INTO watchlists (owner, symbols, version, updated_at, organisation_id)
        VALUES ('user-ORG', '[]', 1, {NOW}, 'ORG');
    INSERT INTO jobs (id, kind, payload, status, attempts, run_after, created_at, updated_at,
        organisation_id) VALUES ('j-ORG', 'k', '{{}}', 'queued', 0, {NOW}, {NOW}, {NOW}, 'ORG');
    INSERT INTO research_runs (id, symbol, question, status, state, attempts, cancel_requested,
        created_at, updated_at, organisation_id)
        VALUES ('r-ORG', 'S', '', 'done', '{{}}', 0, false, {NOW}, {NOW}, 'ORG');
    INSERT INTO research_events (run_id, step, state, detail, at, organisation_id)
        VALUES ('r-ORG', 'price', 'done', '', {NOW}, 'ORG');
    INSERT INTO ai_usage (id, feature, model, state, input_tokens, output_tokens, cost_micros,
        trace_id, created_at, organisation_id)
        VALUES ('a-ORG', 'chat', 'm', 'done', 1, 1, 1, '', {NOW}, 'ORG');
"""

Run = Callable[..., Awaitable[Any]]


@pytest.fixture
async def owner(postgres_server: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(postgres_server)
    await run(engine, "DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    await migrate(engine)
    yield engine
    await engine.dispose()


@pytest.fixture
async def sign_in(owner: AsyncEngine) -> AsyncIterator[Callable[[str], str]]:
    """The address for a process: a login of its own that has the rights of one role."""
    for role in ROLES:
        await run(
            owner,
            f"DROP ROLE IF EXISTS test_{role}; "
            f"CREATE ROLE test_{role} LOGIN PASSWORD 'test' IN ROLE {role}",
        )
    yield lambda role: owner.url.set(username=f"test_{role}", password="test").render_as_string(
        hide_password=False
    )
    for role in ROLES:
        await run(owner, f"DROP ROLE test_{role}")


@pytest.fixture
async def as_role(sign_in: Callable[[str], str]) -> AsyncIterator[dict[str, AsyncEngine]]:
    engines = {role: create_engine(sign_in(role)) for role in ROLES}
    yield engines
    for engine in engines.values():
        await engine.dispose()


async def run(engine: AsyncEngine, sql: str) -> Any:
    """Run statements in one transaction. Returns the first value of the last one, if it has any.

    It works for the first organisation, as the app does unless it is told otherwise.
    """
    return await run_for(FIRST_ORGANISATION, engine, sql)


async def run_for(organisation: str, engine: AsyncEngine, sql: str) -> Any:
    async with engine.begin() as connection:
        await connection.execute(
            text("SELECT set_config('app.organisation_id', :id, true)"), {"id": organisation}
        )
        value = None
        for statement in filter(str.strip, sql.split(";")):
            result = await connection.execute(text(statement))
            value = result.scalar() if result.returns_rows else None
        return value


async def refused(engine: AsyncEngine, sql: str) -> str:
    with pytest.raises(DBAPIError) as caught:
        await run(engine, sql)
    return str(caught.value.orig)


async def test_up_down_and_up_again(owner: AsyncEngine) -> None:
    async def schema() -> list[Any]:
        async with owner.connect() as connection:
            rows = await connection.execute(
                text(
                    "SELECT table_name, column_name, data_type, numeric_precision, numeric_scale "
                    "FROM information_schema.columns WHERE table_schema = 'public' ORDER BY 1, 2"
                )
            )
            rights = await connection.execute(
                text(
                    "SELECT relname, array(SELECT unnest(relacl)::text ORDER BY 1) FROM pg_class "
                    "WHERE relnamespace = 'public'::regnamespace AND relname <> 'alembic_version' "
                    "ORDER BY 1"
                )
            )
            return [*rows.all(), *rights.all()]

    before = await schema()
    await migrate(owner)
    assert await schema() == before
    await downgrade(owner, "-1")
    await migrate(owner)
    assert await schema() == before
    await run(owner, "SELECT add_bars_month('2026-12-23')")
    await downgrade(owner, "0005")  # before the roles
    assert not await run(
        owner, "SELECT count(*) FROM pg_class WHERE relacl::text LIKE '%harness_%'"
    )
    await downgrade(owner, "base")
    await migrate(owner)
    assert await schema() == before


async def test_money_and_times_have_the_right_types(owner: AsyncEngine) -> None:
    await run(owner, SAMPLE)
    assert str(await run(owner, "SELECT price FROM fills")) == "10.0525"
    wrong = """
        SELECT string_agg(table_name || '.' || column_name, ', ')
        FROM information_schema.columns
        WHERE table_schema = 'public' AND (
            data_type IN ('timestamp without time zone', 'real', 'double precision', 'money')
            OR data_type = 'numeric' AND (numeric_precision, numeric_scale) <> (20, 4)
                AND table_name <> 'order_drafts' -- older: a shown estimate in whole paise
        )
    """
    assert await run(owner, wrong) is None


async def test_only_core_writes_orders_and_the_ledger(
    owner: AsyncEngine, as_role: dict[str, AsyncEngine]
) -> None:
    for role in ("harness_api", "harness_worker"):
        for statement in filter(str.strip, SAMPLE.split(";")):
            assert "permission denied for table" in await refused(as_role[role], statement)
    await run(as_role["harness_core"], SAMPLE)
    await run(as_role["harness_core"], "UPDATE orders SET state = 'CANCELED'")
    for role in ("harness_api", "harness_worker"):
        for change in ("UPDATE orders SET state = 'FILLED'", "DELETE FROM orders"):
            assert "permission denied for table orders" in await refused(as_role[role], change)
        assert await run(as_role[role], "SELECT state FROM orders") == "CANCELED"
    assert await run(owner, "SELECT sum(amount) FROM ledger_lines") == 0


async def test_nobody_changes_the_past(owner: AsyncEngine, as_role: dict[str, AsyncEngine]) -> None:
    await run(owner, SAMPLE)
    column = {"order_events": "type = 'x'", "ledger_lines": "amount = 0", "audit_log": "actor = ''"}
    column["forecasts"] = "decision = 'accepted'"
    for table in APPEND_ONLY:
        for change in (
            f"UPDATE {table} SET {column[table]}",
            f"DELETE FROM {table}",
            f"TRUNCATE {table}",
        ):
            for role in ROLES:
                assert f"permission denied for table {table}" in await refused(
                    as_role[role], change
                )
            # The owner has every right, so for it there is a trigger.
            assert f"{table} is append-only" in await refused(owner, change)


async def test_two_processes_write_one_audit_chain(
    owner: AsyncEngine, as_role: dict[str, AsyncEngine]
) -> None:
    async def write(role: str) -> None:
        sessions = create_sessions(as_role[role])
        for number in range(500):
            async with sessions.begin() as session:
                await Audit(role).add(session, "test", target=str(number))

    async def watch() -> None:
        """A check while others write must not call their new rows damage."""
        while not writing.done():
            check = await verify(create_sessions(as_role["harness_worker"]))
            assert check.ok, check

    writing = asyncio.gather(write("harness_core"), write("harness_api"))
    await asyncio.gather(writing, watch())
    check = await verify(create_sessions(owner))
    assert check.ok and check.rows == 1000
    turns = """
        SELECT count(*) FROM audit_log a JOIN audit_log b
            ON b.seq = a.seq + 1 AND a.code_version <> b.code_version
    """
    assert await run(owner, turns) > 100  # both wrote at once, not one after the other

    # An upsert is an update too.
    upsert = (
        "INSERT INTO audit_log SELECT * FROM audit_log WHERE seq = 1 "
        "ON CONFLICT (seq) DO UPDATE SET actor = 'nobody'"
    )
    for role in ROLES:
        assert "permission denied for table audit_log" in await refused(as_role[role], upsert)
    assert "audit_log is append-only" in await refused(owner, upsert)


async def test_the_worker_moves_a_model_and_changes_nothing_else_of_it(
    as_role: dict[str, AsyncEngine],
) -> None:
    worker, api = as_role["harness_worker"], as_role["harness_api"]
    model = f"""
        INSERT INTO models VALUES ('m', 'h', 'h5_t0.03_l0.03', 5, false, 'f', 'd', 'c',
            '2025-01-01', '2026-01-01', '{{}}', false, {NOW}, 'candidate', 'Asha', 'Added', {NOW})
    """
    assert "permission denied for table models" in await refused(api, model)
    await run(worker, model)
    await run(worker, "UPDATE models SET stage = 'shadow', stage_by = 'Asha'")
    for change in ("UPDATE models SET approved = true", "DELETE FROM models"):
        assert "permission denied for table models" in await refused(worker, change)
    assert "permission denied" in await refused(api, "UPDATE models SET stage = 'active'")
    assert await run(api, "SELECT stage FROM models") == "shadow"


async def test_the_worker_adds_forecasts_only_before_the_result(
    owner: AsyncEngine, as_role: dict[str, AsyncEngine]
) -> None:
    def forecast(number: int, target: str) -> str:
        return f"""
            INSERT INTO forecasts (seq, id, instrument_id, model_version, decision, made_at,
                recorded_at, base_day, target_day, late, is_sample, payload, previous_hash, hash)
            VALUES ({number}, 'f{number}', 'NSE:ZELQORA', 'm', 'rejected', now(), now(),
                current_date, {target}, false, true, '{{}}', '', '')
        """

    worker = as_role["harness_worker"]
    await run(worker, forecast(1, "current_date + 5"))
    for engine in (worker, owner):  # the owner has every right, and still can't
        assert "has closed" in await refused(engine, forecast(2, "current_date - 1"))
    assert "permission denied" in await refused(
        as_role["harness_api"], forecast(3, "current_date + 5")
    )
    assert await run(owner, "SELECT count(*) FROM forecasts") == 1


async def test_a_repeat_is_refused(owner: AsyncEngine) -> None:
    await run(owner, SAMPLE)
    again = "INSERT INTO processed_events VALUES ('relay', 'e1', now())"
    await run(owner, again)
    await run(owner, again.replace("relay", "alerts"))
    for repeat in (
        "INSERT INTO orders SELECT 'o2', account_id, idempotency_key, instrument_id, side, "
        "order_type, quantity, NULL, NULL, state, 0, created_at, updated_at FROM orders",
        f"INSERT INTO order_events VALUES ('o', 1, 'e2', 'filled', '{{}}', NULL, {NOW})",
        again,
    ):
        with pytest.raises(IntegrityError, match="duplicate key"):
            await run(owner, repeat)


async def test_a_new_month_of_bars_gets_its_partition(as_role: dict[str, AsyncEngine]) -> None:
    worker = as_role["harness_worker"]
    december, january = BAR.format("2026-12-31 23:59:59+00"), BAR.format("2027-01-01 00:00+00")
    assert "no partition of relation" in await refused(worker, december)
    # Two at once, as two workers would, and then again.
    add = "SELECT add_bars_month('2026-12-15')"
    await asyncio.gather(*(run(worker, add) for _ in range(5)))
    await run(worker, december)
    assert "no partition of relation" in await refused(worker, january)
    await run(worker, "SELECT add_bars_month('2027-01-31')")
    await run(worker, january)
    rows = "SELECT string_agg(tableoid::regclass::text, ' ' ORDER BY start) FROM bars"
    assert await run(worker, rows) == "bars_2026_12 bars_2027_01"
    assert "permission denied" in await refused(as_role["harness_api"], add)
    assert "permission denied" in await refused(worker, "CREATE TABLE mine (id int)")


async def test_every_table_says_who_may_use_it(owner: AsyncEngine) -> None:
    """A migration that adds a table must grant its rights, or no process can use it."""
    forgotten = """
        SELECT string_agg(relname, ', ') FROM pg_class
        WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p')
            AND relname <> 'alembic_version'
            AND NOT has_table_privilege('harness_api', oid, 'SELECT')
    """
    assert await run(owner, forgotten) is None
    for role in ("harness_core", "harness_worker"):
        for table in (
            *("users", "login_sessions", "login_attempts", "login_steps", "recovery_codes"),
            "layouts",
            "watchlists",
            "workspaces",
            "guides",
            "alert_targets",
        ):
            may_read = f"SELECT has_table_privilege('{role}', '{table}', 'SELECT')"
            assert await run(owner, may_read) is False


async def test_news_is_stored_by_the_api_and_the_worker_and_never_rewritten(
    as_role: dict[str, AsyncEngine],
) -> None:
    for number, role in enumerate(("harness_api", "harness_worker")):
        story = Event(
            id=str(number),
            title="US Federal Reserve raises interest rates",
            category="economic",
            severity="high",
            country=None,
            source="Test Wire",
            url=None,
            occurred_at=None,
        )
        store = EventStore(create_sessions(as_role[role]), PROVIDER)
        assert await store.save([story]) == 1
        assert await store.save([story]) == 0
        assert (await store.find(Wanted(), 1))[0]["linked_stocks"] > 0
        for change in ("UPDATE world_events SET title = 'x'", "DELETE FROM world_events"):
            assert "permission denied for table world_events" in await refused(
                as_role[role], change
            )


async def test_todays_app_works_with_the_rights_of_its_role(
    owner: AsyncEngine, sign_in: Callable[[str], str]
) -> None:
    password = "correct horse battery"
    settings = Settings(
        database_url=sign_in("harness_api"),
        auto_migrate=False,
        harness_password=password,
        live_sample_ticks_per_second=0,
    )
    app = create_app(
        settings,
        Overrides(
            provider=PROVIDER,
            provider_factory=make_provider,
            clock=SessionClock(PROVIDER),
            warm_up=False,
        ),
    )
    async with (
        app.router.lifespan_context(app),
        Client(transport=httpx.ASGITransport(app), base_url="http://localhost") as client,
    ):
        client.headers["origin"] = "http://localhost"
        wrong = await client.post("/api/v1/session", json={"password": "wrong" * 4})
        assert wrong.status_code == 401
        assert (await client.post("/api/v1/session", json={"password": password})).is_success
        order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 4}
        assert (await client.post("/api/v1/paper/orders", json=order)).json()["status"] == "OPEN"
        assert (await client.next_session())["positions"][0]["quantity"] == 4
        stop = {"engaged": True, "reason": "Stop"}
        assert (await client.post("/api/v1/paper/kill-switch", json=stop)).is_success
        assert (await client.post("/api/v1/research/backtests", json={})).is_success
        assert (await client.ask("/help"))[-1][0] == "done"
        layout = {"version": 1, "name": "Morning", "panels": [], "sizes": {}}
        layout["chart"] = {"timeframe": None, "style": None, "indicators": {}}
        for _ in range(2):
            assert (await client.post("/api/v1/preferences/layouts", json=layout)).is_success
        gone = await client.delete("/api/v1/preferences/layouts", params={"name": "Morning"})
        assert gone.status_code == 204
        for version in (0, 1):
            watched: dict[str, Any] = {"symbols": ["ZELQORA"], "version": version}
            saved = await client.post("/api/v1/preferences/watchlist", json=watched)
            assert saved.is_success
        person = {"name": "asha", "role": "admin", "password": password, "temporary": False}
        assert (await client.post("/api/v1/users", json=person)).status_code == 201
        again = {"password": password, "temporary": False}
        assert (await client.patch("/api/v1/users/asha", json=again)).is_success
        assert (await client.delete("/api/v1/users/asha")).status_code == 409  # the last admin
        named = {"name": "asha", "password": password}
        assert (await client.post("/api/v1/session", json=named)).is_success
        assert (await client.get("/api/v1/session")).json()["name"] == "asha"
        setup = (await client.post("/api/v1/account/two-step")).json()
        code = {"code": code_at(setup["secret"], int(time.time()) // 30)}
        kept = (await client.post("/api/v1/account/two-step/confirm", json=code)).json()
        assert (await client.post("/api/v1/session", json=named)).status_code == 202
        spare = {"code": kept["recovery_codes"][0]}
        assert (await client.post("/api/v1/session/code", json=spare)).status_code == 204
        assert (await client.delete("/api/v1/account/sessions")).json() == {"ended": 0}
        assert (await client.delete("/api/v1/session")).status_code == 204
    assert await run(owner, "SELECT count(*) FROM audit_log")


async def test_each_process_sees_a_switch_at_once_and_only_the_api_turns_it(
    as_role: dict[str, AsyncEngine],
) -> None:
    api, worker = as_role["harness_api"], as_role["harness_worker"]
    env = Settings(worldmonitor_url="http://worldmonitor.test")
    # Its next look would be in a minute, so what it hears in time came from PostgreSQL.
    switches = Switches("worker", create_sessions(worker), env, poll_seconds=60)
    following = asyncio.create_task(switches.run(worker))
    turned = (
        "INSERT INTO integrations VALUES ('worldmonitor', false, '{}', 1, 'test', now()); "
        "NOTIFY integrations"
    )
    try:
        async with asyncio.timeout(10):
            await switches.changed.wait()
            assert switches.is_on("worldmonitor")

            async def told() -> bool:
                rows = "SELECT count(*) FROM integration_status WHERE process = 'worker'"
                return bool(await run(api, rows))

            await until(told)
            assert "permission denied" in await refused(worker, turned)
            changed = switches.changed
            await run(api, turned)
            await changed.wait()
        assert not switches.is_on("worldmonitor")
    finally:
        following.cancel()
        await asyncio.gather(following, return_exceptions=True)


async def test_a_goal_runs_with_the_rights_of_the_worker(
    owner: AsyncEngine, sign_in: Callable[[str], str], as_role: dict[str, AsyncEngine]
) -> None:
    """The worker finds a goal in any organisation, reads it as its owner and saves the report."""
    await run(owner, RECORDS.replace("ORG", "aaa"))
    await run(
        owner,
        f"INSERT INTO organisations (id, slug, name, created_at) VALUES ('aaa', 'aaa', 'A', {NOW});"
        "UPDATE watchlists SET symbols = '[\"ZELQORA\"]';"
        "INSERT INTO goals VALUES ('g', 'aaa', 'user-aaa', 'user-aaa', 'What changed?', '18:00', "
        f"NULL, '2026-12-31', {NOW}, {NOW}, NULL);"
        "INSERT INTO assistant_settings (owner, settings, updated_at, organisation_id) VALUES "
        f"('user-aaa', '{{\"instructions\": \"Be brief.\"}}', {NOW}, 'aaa');"
        "INSERT INTO assistant_memory (id, owner, fact, created_at, organisation_id) VALUES "
        f"('f', 'user-aaa', 'I only trade large companies.', {NOW}, 'aaa')",
    )
    model = ScriptedModel(steps=[Step("ZELQORA was quiet.")])
    services = await build_services(
        Settings(
            database_url=sign_in("harness_worker"),
            auto_migrate=False,
            live_sample_ticks_per_second=0,
        ),
        Overrides(provider=PROVIDER, warm_up=False, chat_model=model),
        trading=False,
    )
    evening = datetime(2026, 12, 23, 18, 5, tzinfo=IST)
    queue, functions = JobQueue(services.sessions), goal_jobs(services)
    try:
        scheduler = Scheduler(queue, [services.goals.due], clock=lambda: evening)
        assert await scheduler.look() == 1
        job = await queue.claim(functions)
        assert job is not None
        await JobRunner(queue, functions)._run(job, time.monotonic(), asyncio.Event())
    finally:
        await services.close()
    found = "SELECT status || coalesce(error, '') FROM goal_runs"
    assert await run_for("aaa", as_role["harness_api"], found) == "done"
    report = await run_for("aaa", as_role["harness_api"], "SELECT report FROM goal_runs")
    assert "ZELQORA" in report
    prompt = model.seen[0][0].text
    assert "Be brief." in prompt and "I only trade large companies." in prompt
    assert await run(as_role["harness_api"], "SELECT count(*) FROM goal_runs") == 0
    worker = as_role["harness_worker"]
    for column in ("password_hash", "totp_secret", "email"):
        assert "permission denied" in await refused(worker, f"SELECT {column} FROM users")
    for change in (
        "DELETE FROM goals",
        "UPDATE goals SET text = 'x'",
        "DELETE FROM goal_runs",
        "DELETE FROM assistant_memory",
    ):
        assert "permission denied" in await refused(worker, change)


async def test_the_idea_desk_works_with_the_rights_of_the_worker(
    owner: AsyncEngine, sign_in: Callable[[str], str], as_role: dict[str, AsyncEngine]
) -> None:
    """It finds each organisation, queues and does its research and saves a fixed brief."""
    await run(
        owner,
        f"INSERT INTO organisations (id, slug, name, created_at) VALUES ('aaa', 'aaa', 'A', {NOW})",
    )
    services = await build_services(
        Settings(
            database_url=sign_in("harness_worker"),
            auto_migrate=False,
            live_sample_ticks_per_second=0,
            idea_desk_stocks=1,
        ),
        Overrides(provider=PROVIDER, warm_up=False),
        trading=False,
    )
    evening = datetime(2026, 12, 18, 19, 0, tzinfo=IST)
    desk = idea_desk(services, lambda: evening)
    now = [datetime.now(UTC)]
    queue, functions = JobQueue(services.sessions, clock=lambda: now[0]), desk.functions()
    try:
        leads = LeadDay(day=LAST_SESSION, synthetic=True, leads=(lead("ZELQORA", 1),))
        assert await services.leads.save(leads)
        assert await Scheduler(queue, [desk.plan], clock=lambda: evening).look() == 2
        while (job := await queue.claim(functions)) is not None:
            await JobRunner(queue, functions)._run(job, time.monotonic(), asyncio.Event())
            while await services.research.service.run_one("test"):
                pass
            now[0] += timedelta(minutes=1)
    finally:
        await services.close()
    api, worker = as_role["harness_api"], as_role["harness_worker"]
    for organisation in ("default", "aaa"):
        found = await run_for(organisation, api, "SELECT payload FROM idea_briefs")
        assert '"why_not":null' in found
        count = "SELECT count(*) FROM idea_briefs"
        assert await run_for(organisation, api, count) == 1
    assert await run_for("bbb", api, "SELECT count(*) FROM idea_briefs") == 0
    assert "permission denied" in await refused(worker, "DELETE FROM idea_briefs")
    assert "permission denied" in await refused(api, "UPDATE idea_briefs SET payload = 'x'")


async def test_the_apps_login_can_not_open_the_lock(owner: AsyncEngine) -> None:
    """``infra/postgres/roles.sh`` gives the app a login with the rights of the three processes. It
    owns nothing, so row security, the triggers and the tables are out of its reach."""
    await run(
        owner,
        "DROP ROLE IF EXISTS test_app; CREATE ROLE test_app LOGIN PASSWORD 'test'; "
        "GRANT harness_core, harness_api, harness_worker TO test_app",
    )
    address = owner.url.set(username="test_app", password="test")
    app = create_engine(address.render_as_string(hide_password=False))
    try:
        assert await run(app, "SELECT version_num FROM alembic_version")
        for change in (
            "ALTER TABLE users NO FORCE ROW LEVEL SECURITY",
            "ALTER TABLE users DISABLE ROW LEVEL SECURITY",
            "DROP POLICY organisation ON users",
            "ALTER TABLE fills DISABLE TRIGGER USER",
            "DROP TABLE users",
        ):
            assert "must be owner" in await refused(app, change), change
        organisations = Organisations(create_sessions(app), allow_more=True)
        assert await organisations.why_no_more() is None
        as_owner = Organisations(create_sessions(owner), allow_more=True)
        assert await as_owner.why_no_more() is not None
    finally:
        await app.dispose()
        await run(owner, "DROP ROLE test_app")


async def test_every_customers_table_is_locked(owner: AsyncEngine) -> None:
    """A table is on the list of the shared ones, or PostgreSQL keeps its rows apart."""
    async with owner.connect() as connection:
        open_ones = await connection.scalars(
            text(
                "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
                "AND relkind IN ('r', 'p') AND NOT relispartition "
                "AND NOT (relrowsecurity AND relforcerowsecurity)"
            )
        )
    assert set(open_ones) - {"alembic_version"} == SHARED


@pytest.mark.parametrize(
    "table",
    [
        *("users", "conversations", "messages", "watchlists", "jobs"),
        *("research_runs", "research_events", "ai_usage"),
    ],
)
async def test_a_forgotten_filter_finds_nothing(
    owner: AsyncEngine, as_role: dict[str, AsyncEngine], table: str
) -> None:
    await run(owner, RECORDS.replace("ORG", "aaa") + RECORDS.replace("ORG", "bbb"))
    api = as_role["harness_api"]
    count = f"SELECT count(*) FROM {table}"
    async with api.begin() as connection:  # nobody said whose work this is
        assert await connection.scalar(text(count)) == 0
    for organisation in ("aaa", "bbb"):
        assert await run_for(organisation, api, count) == 1
        found = await run_for(organisation, api, f"SELECT organisation_id FROM {table}")
        assert found == organisation
    if table == "research_events":  # nobody may change one
        assert "permission denied" in await refused(api, f"DELETE FROM {table}")
        return
    # Nor does it change, remove or add anything of the other.
    await run_for("aaa", api, f"UPDATE {table} SET organisation_id = organisation_id")
    move = f"UPDATE {table} SET organisation_id = 'bbb'"
    async with api.begin() as connection:
        await connection.execute(text("SELECT set_config('app.organisation_id', 'aaa', true)"))
        with pytest.raises(DBAPIError, match="row-level security"):
            await connection.execute(text(move))
    assert await run(owner, count) == 2


async def test_a_message_can_not_name_a_chat_of_another_organisation(owner: AsyncEngine) -> None:
    await run(owner, RECORDS.replace("ORG", "aaa") + RECORDS.replace("ORG", "bbb"))
    stray = (
        "INSERT INTO messages (id, conversation_id, role, content, tool_calls, created_at, "
        f"organisation_id) VALUES ('x', 'chat-aaa', 'user', 'hi', '[]', {NOW}, 'bbb')"
    )
    with pytest.raises(IntegrityError):
        await run(owner, stray)


async def test_a_step_can_not_name_a_research_run_of_another_organisation(
    owner: AsyncEngine,
) -> None:
    await run(owner, RECORDS.replace("ORG", "aaa") + RECORDS.replace("ORG", "bbb"))
    stray = (
        "INSERT INTO research_events (run_id, step, state, detail, at, organisation_id) "
        f"VALUES ('r-aaa', 'price', 'done', '', {NOW}, 'bbb')"
    )
    with pytest.raises(IntegrityError):
        await run(owner, stray)


async def test_a_page_of_the_activity_log_skips_the_rows_of_others(
    owner: AsyncEngine, as_role: dict[str, AsyncEngine]
) -> None:
    rows = (
        "INSERT INTO audit_log (seq, at, actor, action, code_version, previous_hash, hash, "
        "organisation_id) SELECT n, now(), 'system', 'order.place', '', '', '', {whose} "
        "FROM generate_series({since}, {until}) n"
    )
    await run(owner, "ALTER TABLE audit_log NO FORCE ROW LEVEL SECURITY")
    await run(owner, rows.format(whose="NULL", since=1, until=5))
    await run(owner, rows.format(whose="'default'", since=6, until=10))
    await run(owner, rows.format(whose="'other'", since=11, until=20000))
    await run(owner, "ALTER TABLE audit_log FORCE ROW LEVEL SECURITY; ANALYZE audit_log")
    plans: list[str] = []

    def explain(connection: Any, _: Any, sql: str, values: Any, *__: Any) -> None:
        if sql.startswith("SELECT audit_log"):
            found = connection.exec_driver_sql(f"EXPLAIN {sql}", tuple(values))
            plans.append("\n".join(found.scalars()))

    api = as_role["harness_api"]
    event.listen(api.sync_engine, "before_cursor_execute", explain)
    found, following = await read_page(create_sessions(api), before=None, limit=100)
    assert [row.seq for row in found] == list(range(10, 0, -1)) and following is None
    assert "ix_audit_log_organisation_seq" in plans[0]


async def test_a_closed_connection_is_replaced_before_it_is_used(owner: AsyncEngine) -> None:
    pid = "SELECT pg_backend_pid()"
    other = create_engine(owner.url.render_as_string(hide_password=False))
    try:
        first = await run(other, pid)
        assert await run(other, pid) == first
        await run(owner, f"SELECT pg_terminate_backend({first})")
        await asyncio.sleep(0.1)
        assert await run(other, pid) != first
    finally:
        await other.dispose()


async def test_a_connection_that_waited_is_tested_first(
    owner: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also when the driver did not hear that the other end is gone."""
    asked: list[bool] = []
    ping = owner.dialect.do_ping

    def do_ping(connection: Any) -> bool:
        asked.append(True)
        if len(asked) > 1:
            raise owner.dialect.loaded_dbapi.InterfaceError("gone")
        return ping(connection)

    monkeypatch.setattr(owner.dialect, "do_ping", do_ping)
    pid = "SELECT pg_backend_pid()"
    first = await run(owner, pid)
    assert await run(owner, pid) == first and asked == []
    monkeypatch.setattr("harness_api.db._IDLE_SECONDS", 0)
    assert await run(owner, pid) == first and asked == [True]
    assert await run(owner, pid) != first
