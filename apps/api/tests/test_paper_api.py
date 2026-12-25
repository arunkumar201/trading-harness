"""The paper endpoints, with the API writing the account itself and with ``core`` writing it."""

from __future__ import annotations

import ast
import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any

import harness_api
import httpx
import pytest
from api_support import PROVIDER, Client, Connect, client_for, until
from harness.orders import TRANSITIONS, VIEW_STATUS, OrderState
from harness.testing import SessionClock
from harness_api.audit import Audit
from harness_api.core.service import Core
from harness_api.core.service import create_app as create_core_app
from harness_api.db import AuditRow, create_engine, create_sessions, migrate
from harness_api.errors import ERROR_CODES, MEANINGS
from harness_api.paper import PaperService
from harness_api.settings import Settings
from sqlalchemy import select

PASSWORD = "correct horse battery"
SECRET = "test-only-" + "x" * 32
OWN = {"Origin": "http://localhost"}
NO_HASH = {"draft_hash": "0" * 64}
ORDERS = "/api/v1/paper/orders"
ACCOUNT = "/api/v1/paper/account"
STATE = "/api/v1/paper/trading-state"
LIMITS = "/api/v1/paper/limits"
ORDER: dict[str, Any] = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}


class NoLease:
    """Stands in for the lease, which needs PostgreSQL. ``test_core.py`` tests the real one."""

    account_id = "test"
    renew_every = 60.0

    def __init__(self) -> None:
        self.token: int | None = None

    def holds(self) -> bool:
        return self.token is not None

    async def try_take(self) -> bool:
        self.token = 1
        return True

    async def release(self) -> None:
        self.token = None

    async def fence(self, _: Any) -> None:
        pass


class CoreProcess(httpx.AsyncBaseTransport):
    """``core`` in this process. ``stop`` makes it unreachable, as a stopped one is."""

    def __init__(self, database_url: str) -> None:
        self._engine = create_engine(database_url)
        paper = PaperService(
            create_sessions(self._engine), PROVIDER, Audit("core"), clock=SessionClock(PROVIDER)
        )
        self.core = Core(paper, NoLease(), Path("run"), refresh_every=0.05)  # type: ignore[arg-type]
        self._http = httpx.ASGITransport(create_core_app(self.core, SECRET))
        self._stop = asyncio.Event()
        self._running: asyncio.Task[None] | None = None

    async def start(self) -> None:
        await migrate(self._engine)
        self._running = asyncio.create_task(self.core.run(self._stop))

        async def ready() -> bool:
            return self.core.ready()

        await until(ready)

    async def stop(self) -> None:
        self._stop.set()
        if self._running is not None:
            await self._running
        self._running = None
        await self._engine.dispose()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self._running is None:
            raise httpx.ConnectError("refused", request=request)
        return await self._http.handle_async_request(request)


Start = Callable[..., AbstractAsyncContextManager[Client]]


@pytest.fixture
async def core(database_url: str) -> AsyncIterator[CoreProcess]:
    process = CoreProcess(database_url)
    await process.start()
    yield process
    await process.stop()


@pytest.fixture
def through_core(connect: Connect, core: CoreProcess) -> Start:
    @asynccontextmanager
    async def start(**settings: Any) -> AsyncIterator[Client]:
        async with connect(
            core=core, core_url="http://core.test", core_secret=SECRET, **settings
        ) as client:
            yield client

    return start


@pytest.fixture(params=["api", "core"])
def start(request: pytest.FixtureRequest) -> Start:
    """The app with either writer. Both must answer the same."""
    name = "connect" if request.param == "api" else "through_core"
    found: Start = request.getfixturevalue(name)
    return found


def code(reply: httpx.Response) -> tuple[int, str]:
    return reply.status_code, reply.json()["error"]["code"]


# --- the states -------------------------------------------------------------------------------


def test_each_state_maps_to_one_status() -> None:
    assert len(OrderState) == 11
    assert set(VIEW_STATUS) == set(OrderState) == set(TRANSITIONS)
    assert set(VIEW_STATUS.values()) == {"OPEN", "PARTIAL", "COMPLETE", "CANCELLED", "REJECTED"}
    with pytest.raises(KeyError):
        VIEW_STATUS["NEW_STATE"]  # type: ignore[index]


async def test_an_order_shows_its_exact_state(start: Start) -> None:
    async with start() as client:
        placed = (await client.post(ORDERS, json=ORDER)).json()
        assert (placed["status"], placed["state"]) == ("OPEN", "ACCEPTED")
        denied = await client.post(ORDERS, json={**ORDER, "quantity": 9_999_999})
        assert denied.status_code == 200  # a refusal by a limit is a normal answer
        assert denied.json()["status"] == "REJECTED" and denied.json()["state"] == "DENIED"
        assert denied.json()["reason_code"] and denied.json()["reason"]
        account = await client.next_session()
        (done,) = (order for order in account["orders"] if order["id"] == placed["id"])
        assert (done["status"], done["state"]) == ("COMPLETE", "FILLED")


# --- placing, cancelling and listing ----------------------------------------------------------


async def test_a_repeat_returns_the_first_order(start: Start) -> None:
    async with start() as client:
        order = {**ORDER, "client_order_id": "mine-1"}
        first, again = [(await client.post(ORDERS, json=order)).json() for _ in range(2)]
        assert first["id"] == again["id"]
        assert len((await client.get(ORDERS)).json()["orders"]) == 1


async def test_an_id_used_for_another_order_is_a_conflict(start: Start) -> None:
    async with start() as client:
        order = {**ORDER, "client_order_id": "mine-1"}
        first = (await client.post(ORDERS, json=order)).json()
        other = await client.post(ORDERS, json={**order, "quantity": order["quantity"] + 1})
        assert code(other) == (409, "conflict") and "another order" in other.text
        assert (await client.post(ORDERS, json=order)).json()["id"] == first["id"]
        assert len((await client.get(ORDERS)).json()["orders"]) == 1


@pytest.mark.parametrize("given", [None, "", "draft-1", "x" * 65])
async def test_an_order_needs_an_id_of_its_own(client: Client, given: str | None) -> None:
    reply = await client.post(ORDERS, json={**ORDER, "client_order_id": given})
    assert code(reply) == (422, "invalid_request") and "client_order_id" in reply.text


async def test_orders_come_newest_first_in_pages(start: Start) -> None:
    async with start() as client:
        placed = [(await client.post(ORDERS, json=ORDER)).json()["id"] for _ in range(5)]
        account = (await client.get(ACCOUNT)).json()
        found: list[str] = []
        cursor, pages = None, 0
        while pages == 0 or cursor:
            query = {"limit": 2} | ({"cursor": cursor} if cursor else {})
            page = (await client.get(ORDERS, params=query)).json()
            # An order placed meanwhile doesn't shift the pages.
            await client.post(ORDERS, json=ORDER)
            found += [order["id"] for order in page["orders"]]
            cursor, pages = page["next_cursor"], pages + 1
        assert (len(found), pages) == (5, 3)
        assert set(found) == set(placed)
        times = {order["id"]: order["placed_at"] for order in account["orders"]}
        assert [times[i] for i in found] == sorted(times.values(), reverse=True)
        unknown = await client.get(ORDERS, params={"cursor": "nothing"})
        assert code(unknown) == (422, "invalid_request")
        assert (await client.get(ORDERS, params={"limit": 0})).status_code == 422


async def test_the_list_shows_what_filled(start: Start) -> None:
    """Also when nobody has looked at the account since."""
    async with start() as client:
        await client.post(ORDERS, json=ORDER)
        PROVIDER.next_session()

        async def filled() -> bool:
            orders = (await client.get(ORDERS)).json()["orders"]
            return [(o["status"], o["filled_quantity"]) for o in orders] == [("COMPLETE", 1)]

        await until(filled)


async def test_errors_are_the_same_with_either_writer(start: Start) -> None:
    async with start() as client:
        unknown = await client.post(ORDERS, json={**ORDER, "symbol": "NOPE"})
        assert code(unknown) == (404, "unknown_symbol")
        assert code(await client.delete(f"{ORDERS}/nope")) == (404, "not_found")
        order_id = (await client.post(ORDERS, json=ORDER)).json()["id"]
        cancelled = (await client.delete(f"{ORDERS}/{order_id}")).json()
        assert (cancelled["status"], cancelled["state"]) == ("CANCELLED", "CANCELED")
        assert code(await client.delete(f"{ORDERS}/{order_id}")) == (409, "conflict")
        unknown = await client.post("/api/v1/paper/drafts/nope/confirm", json=NO_HASH)
        assert code(unknown) == (404, "not_found")


async def test_the_chat_drafts_and_cancels(start: Start) -> None:
    async with start() as client:
        events = await client.ask("/buy ZELQORA 2")
        draft = next(d["result"]["data"]["draft"] for kind, d in events if kind == "tool_end")
        confirm = f"/api/v1/paper/drafts/{draft['id']}/confirm"
        seen = {"draft_hash": draft["draft_hash"]}
        assert code(await client.post(confirm, json=NO_HASH)) == (409, "draft_changed")
        order = (await client.post(confirm, json=seen)).json()
        assert (order["quantity"], order["state"]) == (2, "ACCEPTED")
        assert (await client.post(confirm, json=seen)).json()["id"] == order["id"]
        events = await client.ask(f"/cancel {order['id']}")
        assert next(d for kind, d in events if kind == "tool_end")["ok"] is True
        (listed,) = (await client.get(ORDERS)).json()["orders"]
        assert listed["state"] == "CANCELED"


# --- roles ------------------------------------------------------------------------------------


async def test_roles_hold_with_either_writer(start: Start) -> None:
    async with start(harness_password=PASSWORD) as owner:
        await owner.post("/api/v1/session", json={"password": PASSWORD}, headers=OWN)
        owner.headers.update(OWN)
        who = {}
        for role in ("admin", "trader", "viewer"):
            person = {"name": role, "role": role, "password": PASSWORD, "temporary": False}
            assert (await owner.post("/api/v1/users", json=person)).status_code == 201
            who[role] = client_for(owner)
            who[role].headers.update(OWN)
            await who[role].post("/api/v1/session", json={"name": role, "password": PASSWORD})
        order = (await who["trader"].post(ORDERS, json=ORDER)).json()
        assert (await who["viewer"].get(ORDERS)).json()["orders"][0]["id"] == order["id"]

        stop, go = ({"state": s, "reason": "x"} for s in ("HALTED", "ACTIVE"))
        limits = (await who["viewer"].get(ACCOUNT)).json()["limits"]
        lower = {"limits": {**limits, "max_quantity": 5}, "reason": "Smaller"}
        for reply in (
            await who["viewer"].post(ORDERS, json=ORDER),
            await who["viewer"].delete(f"{ORDERS}/{order['id']}"),
            await who["viewer"].post(STATE, json=stop),
            await who["trader"].post(LIMITS, json=lower),
        ):
            assert code(reply) == (403, "forbidden")
        assert (await who["trader"].post(STATE, json=stop)).json()["trading_state"] == "HALTED"
        assert code(await who["trader"].post(STATE, json=go)) == (403, "forbidden")
        assert (await who["admin"].post(STATE, json=go)).json()["trading_state"] == "ACTIVE"

        for _ in range(2):  # a repeat changes nothing
            changed = (await who["admin"].post(LIMITS, json=lower)).json()["limits"]
            assert (changed["max_quantity"], changed["version"]) == (5, limits["version"] + 1)
        stale = {"limits": {**limits, "max_quantity": 6}, "reason": "Typed on an old screen"}
        assert code(await who["admin"].post(LIMITS, json=stale)) == (409, "conflict")
        async with owner.services.sessions() as session:
            rows = (await session.scalars(select(AuditRow))).all()
        actors = {row.action: row.actor for row in rows}
        assert actors["order.place"].startswith("session:trader:")
        assert actors["limits.change"].startswith("session:admin:")


# --- core is stopped --------------------------------------------------------------------------


async def test_with_core_stopped_writes_give_503_and_reads_work(
    through_core: Start, core: CoreProcess
) -> None:
    async with through_core() as client:
        order = (await client.post(ORDERS, json=ORDER)).json()
        events = await client.ask("/buy ZELQORA 2")
        draft = next(d["result"]["data"]["draft"] for kind, d in events if kind == "tool_end")
        limits = (await client.get(ACCOUNT)).json()["limits"]
        await core.stop()
        for reply in (
            await client.post(ORDERS, json=ORDER),
            await client.delete(f"{ORDERS}/{order['id']}"),
            await client.post(STATE, json={"state": "HALTED", "reason": "x"}),
            await client.post("/api/v1/paper/kill-switch", json={"engaged": True}),
            await client.post(LIMITS, json={"limits": limits, "reason": "x"}),
            await client.post(
                f"/api/v1/paper/drafts/{draft['id']}/confirm",
                json={"draft_hash": draft["draft_hash"]},
            ),
        ):
            assert code(reply) == (503, "core_unavailable")
            assert "nothing was changed" in reply.json()["error"]["message"]
        events = await client.ask(f"/cancel {order['id']}")
        assert next(d for kind, d in events if kind == "tool_end")["ok"] is False

        assert (await client.get(ACCOUNT)).json()["orders"][0]["state"] == "ACCEPTED"
        assert [o["id"] for o in (await client.get(ORDERS)).json()["orders"]] == [order["id"]]
        assert (await client.get("/readyz")).status_code == 200
        assert (await client.get("/api/v1/services")).json()["trading"]["state"] == "ACTIVE"


async def test_the_api_saves_nothing_when_core_owns_the_account(
    through_core: Start, core: CoreProcess
) -> None:
    async with through_core() as client:
        await client.post(ORDERS, json=ORDER)
        await core.stop()

        async def version() -> int:
            async with client.services.sessions() as session:
                found, _ = await client.services.paper._load(session)
                return found

        before = await version()
        assert (await client.next_session())["positions"][0]["quantity"] == 1  # shown, not saved
        assert await version() == before
        with pytest.raises(RuntimeError, match="only core"):
            await client.services.paper.apply(lambda account: account.set_kill_switch, "x")


async def test_a_wrong_secret_does_not_sign_the_person_out(
    connect: Connect, core: CoreProcess
) -> None:
    async with connect(core=core, core_url="http://core.test", core_secret="y" * 40) as client:
        assert code(await client.post(ORDERS, json=ORDER)) == (503, "core_unavailable")


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (httpx.ReadTimeout("slow"), "outcome_unknown"),
        (httpx.Response(502, text="<html>"), "outcome_unknown"),
    ],
)
async def test_an_unclear_answer_is_never_called_a_failure(
    connect: Connect, answer: Any, expected: str
) -> None:
    async def reply(_: httpx.Request) -> httpx.Response:
        if isinstance(answer, Exception):
            raise answer
        return answer  # type: ignore[no-any-return]

    transport = httpx.MockTransport(reply)
    async with connect(core=transport, core_url="http://core.test", core_secret=SECRET) as client:
        assert code(await client.post(ORDERS, json=ORDER)) == (503, expected)


def test_core_url_needs_a_secret() -> None:
    with pytest.raises(ValueError, match="CORE_SECRET"):
        Settings(core_url="http://core:8001")
    with pytest.raises(ValueError, match="CORE_URL must start"):
        Settings(core_url="core:8001", core_secret=SECRET)


# --- error codes ------------------------------------------------------------------------------


def test_every_error_code_is_documented() -> None:
    """``Client`` in ``api_support`` also checks each error that any test here gets."""
    # These two come before a route is found, so no route can list them.
    assert {c for codes in MEANINGS.values() for c in codes} == ERROR_CODES - {
        "error",
        "method_not_allowed",
    }
    for file in Path(harness_api.__file__).parent.rglob("*.py"):
        for call in ast.walk(ast.parse(file.read_text())):
            if not isinstance(call, ast.Call) or getattr(call.func, "id", "") not in (
                "ApiError",
                "error_response",
            ):
                continue
            given = [a.value for a in call.args[:2] if isinstance(a, ast.Constant)]
            if len(given) == 2:
                assert given[1] in MEANINGS[given[0]], f"{file.name}:{call.lineno} {given}"


# --- performance ------------------------------------------------------------------------------

PERFORMANCE = "/api/v1/paper/performance"


async def test_performance_follows_the_account(start: Start) -> None:
    async with start() as client:
        await client.post(ORDERS, json={**ORDER, "quantity": 10})
        accounts = [(await client.get(ACCOUNT)).json()]
        accounts += [await client.next_session() for _ in range(3)]
        found = (await client.get(PERFORMANCE)).json()
        assert [(p["date"], p["equity"]) for p in found["points"]] == [
            (a["as_of"], a["equity"]) for a in accounts
        ]
        assert accounts[-1]["positions"]
        worth, began = (float(accounts[i]["equity"]) for i in (-1, 0))
        assert found["total_return"]["value"] == pytest.approx(worth / began - 1, abs=1e-6)
        assert found["volatility"] == {
            "value": None,
            "reason": "Needs 21 sessions, and there are 4.",
        }
        assert found["points"][0]["benchmark"] == 100.0
        assert "sample data" in found["benchmark"]["name"] and found["synthetic"] is True

        tool = await client.post("/api/v1/tools/get_paper_performance", json={"arguments": {}})
        assert tool.json()["data"] == found


async def test_performance_before_any_trade(start: Start) -> None:
    async with start() as client:
        found = (await client.get(PERFORMANCE)).json()
        assert [p["equity"] for p in found["points"]] == ["1000000.00"]
        assert found["total_return"] == {
            "value": None,
            "reason": "Needs 2 sessions, and there is 1.",
        }


async def test_performance_needs_a_login(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        assert (await client.get(ACCOUNT)).status_code == 401
        assert (await client.get(PERFORMANCE)).status_code == 401


# --- drafts -----------------------------------------------------------------------------------


async def test_a_draft_is_its_owners_with_either_writer(start: Start) -> None:
    """``core`` must learn who asks, or it would refuse everyone or nobody."""
    password, origin = "correct horse battery", {"origin": "http://localhost"}
    async with start(harness_password=password) as owner:
        await owner.post("/api/v1/session", json={"password": password})
        owner.headers.update(origin)
        people = []
        for name, role in (("asha", "admin"), ("ravi", "trader")):
            person = {"name": name, "role": role, "password": password, "temporary": False}
            assert (await owner.post("/api/v1/users", json=person)).status_code == 201
            people.append(client := client_for(owner))
            await client.post("/api/v1/session", json={"name": name, "password": password})
            client.headers.update(origin)
        asha, ravi = people
        made = await asha.post("/api/v1/tools/draft_paper_order", json={"arguments": ORDER})
        draft = made.json()["data"]["draft"]
        path = f"/api/v1/paper/drafts/{draft['id']}/confirm"
        seen = {"draft_hash": draft["draft_hash"]}
        for other in (ravi, owner):
            assert code(await other.post(path, json=seen)) == (404, "not_found")
        assert (await asha.post(path, json=seen)).json()["status"] == "OPEN"
