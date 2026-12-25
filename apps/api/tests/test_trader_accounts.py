"""Each trader with a paper account of their own: nobody reaches a colleague's.

On PostgreSQL, with the rights that each process has on a server, once where the API writes the
accounts and once with ``core``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from decimal import Decimal
from functools import partial
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest
from api_support import PROVIDER, Client, Connect, client_for, until
from harness.paper import OrderTicket
from harness_api.app import create_app
from harness_api.audit import verify
from harness_api.context import FIRST_ORGANISATION, Caller, Role, acting_as
from harness_api.core.commands import PlaceOrder, Request, Sender, SetTradingState
from harness_api.core.halt import ask
from harness_api.core.reconcile import examine
from harness_api.db import JsonColumn, create_engine, migrate
from harness_api.http import ApiError
from harness_api.settings import Settings
from harness_api.trader_accounts import AccountKey, account_id_of, is_own, organisation_of
from sqlalchemy import text
from trader_support import (
    CHOICE,
    OWN,
    OWN_ACCOUNTS,
    PAPER,
    PASSWORD,
    STOCK,
    Desk,
    FleetProcess,
    account,
    buy,
    desk,
    sign_in,
)

pytestmark = pytest.mark.integration

Open = Callable[..., AbstractAsyncContextManager[Desk]]
_ROLES = ("harness_api", "harness_core")
LIMITS = f"{PAPER}/limits"
STATE = f"{PAPER}/trading-state"
HALT = {"state": "HALTED", "reason": "Something is wrong"}


@pytest.fixture
async def logins(empty_postgres: str) -> AsyncIterator[dict[str, str]]:
    """The address for each process, with the rights of its role and no others."""
    owner = create_engine(empty_postgres)
    await migrate(owner)
    addresses = {}
    async with owner.begin() as connection:
        for role in _ROLES:
            await connection.execute(text(f"DROP ROLE IF EXISTS test_{role}"))
            await connection.execute(
                text(f"CREATE ROLE test_{role} LOGIN PASSWORD 'test' IN ROLE {role}")
            )
            login = owner.url.set(username=f"test_{role}", password="test")
            addresses[role] = login.render_as_string(hide_password=False)
    yield addresses
    async with owner.begin() as connection:
        for role in _ROLES:
            await connection.execute(text(f"DROP ROLE test_{role}"))
    await owner.dispose()


@pytest.fixture
async def database_url(logins: dict[str, str]) -> str:
    return logins["harness_api"]


@pytest.fixture(params=["api", "core"])
def opened(
    request: pytest.FixtureRequest, connect: Connect, logins: dict[str, str], tmp_path: Path
) -> Open:
    """Starts the company. A second call is a restart on the same database."""
    core = partial(FleetProcess, logins["harness_core"], tmp_path / "run")
    return partial(desk, connect, core if request.param == "core" else None)


# --- the acceptance criteria ----------------------------------------------------------------------


async def test_two_traders_of_one_stock_leave_each_other_alone(opened: Open) -> None:
    async with opened() as company:
        await company.give_own_accounts()
        ravi, mira = company["ravi"], company["mira"]
        order = await buy(ravi, 10)
        assert order["status"] == "OPEN"
        untouched = await account(mira)
        assert (untouched["cash"], untouched["orders"]) == ("1000000.00", [])

        await buy(mira, 3)
        await ravi.next_session()
        await company.settled()

        async def filled() -> bool:
            held = [(await account(one))["positions"] for one in (ravi, mira)]
            return all(held)

        await until(filled)
        his, hers = await account(ravi), await account(mira)
        assert [(p["symbol"], p["quantity"]) for p in his["positions"]] == [(STOCK, 10)]
        assert [(p["symbol"], p["quantity"]) for p in hers["positions"]] == [(STOCK, 3)]
        assert Decimal(his["cash"]) < Decimal(hers["cash"]) < 1_000_000
        results = (await mira.get(f"{PAPER}/performance")).json()

        assert (await buy(ravi, 5))["status"] == "OPEN"
        await asyncio.sleep(0.3)
        assert await account(mira) == hers
        assert (await mira.get(f"{PAPER}/performance")).json() == results
        assert (await account(company["vik"]))["positions"] == []  # the shared one
        assert (await verify(company.client.services.sessions)).ok


async def test_no_paper_route_reaches_a_colleague(opened: Open) -> None:
    """Every route of ``/paper``. A new one fails here until it has a try of its own."""
    async with opened() as company:
        await company.give_own_accounts()
        ravi, mira = company["ravi"], company["mira"]
        order = (await buy(ravi, 7))["id"]
        draft = await ravi.post(
            "/api/v1/tools/draft_paper_order",
            json={"arguments": {"symbol": STOCK, "side": "BUY", "quantity": 9}},
        )
        assert draft.status_code == 200, draft.text
        draft = draft.json()["data"]["draft"]
        before = (await account(ravi), (await ravi.get(f"{PAPER}/orders")).json())
        theirs = await company.key("ravi")
        secrets = (order, draft["id"], theirs.own, theirs.owner, "ravi")
        asked = {
            "account": await company.account_id("ravi"),
            "account_id": await company.account_id("ravi"),
            "own": theirs.own,
            "owner": theirs.owner,
            "user_id": theirs.owner,
        }
        ticket = {"symbol": STOCK, "side": "BUY", "quantity": 2, "client_order_id": "one"}
        seen = {"draft_hash": draft["draft_hash"]}
        limits = before[0]["limits"]
        # What a trader may send, and what comes back: found nothing, or did it to their own.
        tries: dict[tuple[str, str], tuple[Any, int]] = {
            ("GET", "/account"): (None, 200),
            ("GET", "/risk"): (None, 200),
            ("GET", "/performance"): (None, 200),
            ("GET", "/orders"): (None, 200),
            ("GET", "/drafts"): (None, 200),
            ("POST", "/orders"): (ticket, 200),
            ("PATCH", f"/orders/{order}"): ({"quantity": 1}, 404),
            ("DELETE", f"/orders/{order}"): (None, 404),
            ("POST", f"/drafts/{draft['id']}/confirm"): (seen, 404),
            ("DELETE", f"/drafts/{draft['id']}"): (None, 404),
            ("POST", "/reset"): ({"starting_cash": "20000", "reason": "x"}, 403),
            ("POST", "/limits"): ({"limits": limits, "reason": "x"}, 403),
            ("POST", "/trading-state"): ({"state": "ACTIVE", "reason": "x"}, 403),
            ("POST", "/kill-switch"): ({"engaged": False, "reason": "x"}, 403),
        }
        paths = create_app(Settings()).openapi()["paths"]
        routes = {
            (method.upper(), path.removeprefix(PAPER))
            for path, item in paths.items()
            for method in item
            if path.startswith(f"{PAPER}/")
        }
        filled = {
            (m, p.replace(order, "{order_id}").replace(draft["id"], "{draft_id}")) for m, p in tries
        }
        assert filled == routes

        headers = {f"X-{name}": value for name, value in asked.items()}
        for (method, path), (body, status) in tries.items():
            for options in ({}, {"params": asked}, {"headers": headers}):
                reply = await mira.request(method, PAPER + path, json=body, **options)
                assert reply.status_code == status, (method, path, reply.text)
                assert not [s for s in secrets if s in reply.text and s not in path], (method, path)
            if isinstance(body, dict) and status == 200:
                bad = await mira.request(method, PAPER + path, json=body | asked)
                assert bad.status_code == 422  # a field that isn't known is refused

        cursor = await mira.get(f"{PAPER}/orders", params={"cursor": order})
        assert cursor.status_code == 422
        assert (await account(ravi), (await ravi.get(f"{PAPER}/orders")).json()) == before
        assert len((await account(mira))["orders"]) == 1

        # An admin isn't let in either. Whoever stops the company can, but not into the account.
        asha = company["asha"]
        for method, path in (("DELETE", f"/orders/{order}"), ("DELETE", f"/drafts/{draft['id']}")):
            assert (await asha.request(method, PAPER + path)).status_code == 404
        mine = await asha.post(f"{PAPER}/reset", json={"starting_cash": "20000", "reason": "Mine"})
        assert mine.json()["cash"] == "20000.00"
        assert (await account(ravi))["cash"] == "1000000.00"


async def test_nothing_else_tells_of_a_colleagues_trades(opened: Open) -> None:
    """Every other thing that can be read without knowing an id, the tools and the log."""
    async with opened() as company:
        await company.give_own_accounts()
        ravi, mira = company["ravi"], company["mira"]
        order = (await buy(ravi, 7))["id"]
        theirs = await company.key("ravi")
        paths = create_app(Settings()).openapi()["paths"]
        streams = {"/api/v1/analysis/stream", "/api/v1/market/stream"}
        for path, item in paths.items():
            if "get" not in item or "{" in path or path in streams:
                continue
            answer = (await mira.get(path)).text
            assert order not in answer and theirs.own not in answer, path

        for tool, asked, status in (
            ("get_paper_account", {}, 200),
            ("get_paper_performance", {}, 200),
            ("cancel_paper_order", {"order_id": order}, 400),
        ):
            reply = await mira.post(f"/api/v1/tools/{tool}", json={"arguments": asked})
            assert reply.status_code == status, reply.text
            assert order not in reply.text.replace(f"id {order}", "")
        assert (await account(ravi))["orders"][0]["status"] == "OPEN"

        def orders_in(page: dict[str, Any]) -> set[str]:
            return {o["id"] for entry in page["entries"] for o in entry["orders"]}

        log = "/api/v1/audit?kind=orders"
        assert orders_in((await ravi.get(log)).json()) == {order}
        assert orders_in((await company["asha"].get(log)).json()) == {order}
        for other in ("mira", "vik"):
            page = (await company[other].get(log)).json()
            assert page["entries"] == []

        made = await company["ravi"].post("/api/v1/account/export", json={})
        own = ZipFile(BytesIO(made.content))
        assert order in own.read("paper/account_now.json").decode()
        assert len(json.loads(own.read("paper/order_history.json"))) == 1
        made = await mira.post("/api/v1/account/export", json={})
        hers = ZipFile(BytesIO(made.content))
        assert not [name for name in hers.namelist() if order.encode() in hers.read(name)]


async def test_an_existing_company_keeps_its_shared_account(opened: Open) -> None:
    async with opened() as company:
        assert (await company["vik"].get(CHOICE)).json() == {
            "own_accounts": False,
            "max_at_stake": "10000000.00",
            "max_day_loss": "300000.00",
        }
        order = await buy(company["ravi"], 4)
        assert order in (await account(company["mira"]))["orders"]
        await company["ravi"].next_session()

        async def booked() -> bool:
            state = json.loads((await _shared_row(company))["state"])
            return bool(state["positions"])

        await until(booked)
        shared = await account(company["mira"])
        saved = await _shared_row(company)
        assert saved["id"] == "default-synthetic"

        await company.give_own_accounts()
        assert await _shared_row(company) == saved
        owner = await sign_in(company.client, None)
        for reader in (owner, company["vik"]):
            assert await account(reader) == shared
        assert (await account(company["ravi"]))["positions"] == []

        # And back: it is as it was, and so is what each trader had meanwhile.
        await buy(company["ravi"], 2)
        reply = await company["asha"].post(CHOICE, json=OWN_ACCOUNTS | {"own_accounts": False})
        assert reply.json()["own_accounts"] is False
        await company.settled()
        assert await account(company["ravi"]) == await account(owner) == shared
        await company.give_own_accounts()
        assert (await account(company["ravi"]))["orders"][0]["quantity"] == 2


async def _shared_row(company: Desk) -> dict[str, Any]:
    async with company.client.services.sessions() as session:
        found = await session.execute(
            text("SELECT id, version, state::text FROM paper_accounts WHERE id LIKE 'default-%'")
        )
        return dict(found.mappings().one())


async def test_one_traders_stop_is_everybodys(opened: Open) -> None:
    async with opened() as company:
        await company.give_own_accounts()
        everyone = ("asha", "ravi", "mira", "vik")
        waiting = await buy(company["ravi"], 2)
        assert waiting["status"] == "OPEN"
        stop = {"state": "HALTED", "reason": "Something is wrong"}
        assert (await company["mira"].post(STATE, json=stop)).json()["trading_state"] == "HALTED"
        for name in everyone:
            shown = await account(company[name])
            assert (shown["trading_state"], shown["trading_state_reason"]) == (
                "HALTED",
                "Something is wrong",
            )
        for name in ("asha", "ravi", "mira"):
            assert (await buy(company[name]))["reason_code"] == "TRADING_HALTED"
        orders = (await company["ravi"].get(f"{PAPER}/orders")).json()["orders"]
        assert {o["status"] for o in orders if o["id"] == waiting["id"]} == {"CANCELLED"}

        # A trader who comes now is stopped too, and only an admin ends it, for all at once.
        late = await company.add("nina", Role.TRADER)
        assert (await buy(late))["reason_code"] == "TRADING_HALTED"
        go = {"state": "ACTIVE", "reason": "Fixed"}
        assert (await company["ravi"].post(STATE, json=go)).status_code == 403
        assert (await company["asha"].post(STATE, json=go)).json()["trading_state"] == "ACTIVE"
        for client in (company["ravi"], company["mira"], late, company["asha"]):
            assert (await buy(client))["status"] == "OPEN"

        only_sells = {"state": "REDUCING", "reason": "Careful"}
        await company["mira"].post(STATE, json=only_sells)
        assert (await buy(company["ravi"]))["reason_code"] == "TRADING_REDUCING"
        assert (await verify(company.client.services.sessions)).ok


async def test_a_stop_reaches_an_account_that_was_away(
    connect: Connect, logins: dict[str, str], tmp_path: Path
) -> None:
    """Its ``Core`` isn't there when the stop comes. It stops before it does anything else."""
    core = partial(FleetProcess, logins["harness_core"], tmp_path / "run")
    async with desk(connect, core) as company:
        await company.give_own_accounts()
        assert company.core is not None
        order = await buy(company["ravi"])
        fleet, key = company.core.fleet, await company.key("ravi")
        away = fleet._others.pop(key)
        away.stop.set()
        fleet._not_before[key] = float("inf")
        await away.task
        with pytest.raises(AssertionError, match="not_writer"):
            await buy(company["ravi"])
        stop = {"engaged": True, "reason": "Stop"}
        assert (await company["mira"].post(f"{PAPER}/kill-switch", json=stop)).status_code == 200
        assert (await account(company["ravi"]))["trading_state"] == "HALTED"
        # The person whose own account is away can stop the others all the same.
        go = {"state": "ACTIVE", "reason": "Go on"}
        assert (await company["asha"].post(STATE, json=go)).status_code == 200
        reply = await company["ravi"].post(f"{PAPER}/kill-switch", json=stop)
        assert (reply.status_code, reply.json()["trading_state"]) == (200, "HALTED")
        assert (await buy(company["mira"]))["reason_code"] == "TRADING_HALTED"

        del fleet._not_before[key]
        await company.settled()
        orders = (await company["ravi"].get(f"{PAPER}/orders")).json()["orders"]
        assert [(o["id"], o["status"]) for o in orders] == [(order["id"], "CANCELLED")]
        # What the server stops, it stops here too.
        await company["asha"].post(STATE, json=go)
        assert await asyncio.to_thread(ask, company.core.folder, "All of it")
        for name in ("asha", "ravi", "mira", "vik"):
            assert (await account(company[name]))["trading_state"] == "HALTED"


async def _away(company: Desk, name: str) -> AccountKey:
    """Close the ``Core`` of this person's account, until its ``_not_before`` is taken out."""
    assert company.core is not None
    fleet, key = company.core.fleet, await company.key(name)
    running = fleet._others.pop(key)
    fleet._not_before[key] = float("inf")
    running.stop.set()
    await running.task
    return key


async def test_nobody_eases_a_stop_for_an_account_that_missed_it(
    connect: Connect, logins: dict[str, str], tmp_path: Path
) -> None:
    """A trader may let their own account sell again, and not one that hasn't stopped yet."""
    core = partial(FleetProcess, logins["harness_core"], tmp_path / "run")
    async with desk(connect, core) as company:
        assert company.core is not None
        await company.give_own_accounts()
        order = await buy(company["ravi"])
        key = await _away(company, "ravi")
        for _ in range(2):  # the second one finds the other accounts stopped already
            assert (await company["asha"].post(STATE, json=HALT)).status_code == 200
        only_sells = {"state": "REDUCING", "reason": "I want to sell"}
        reply = await company["mira"].post(STATE, json=only_sells)
        assert reply.json()["trading_state"] == "REDUCING"
        assert (await account(company["ravi"]))["trading_state"] == "HALTED"
        del company.core.fleet._not_before[key]
        await company.settled()
        his = await account(company["ravi"])
        assert his["trading_state"] == "HALTED"
        assert [(o["id"], o["status"]) for o in his["orders"]] == [(order["id"], "CANCELLED")]
        # And now that it has stopped, its owner may do the same.
        reply = await company["ravi"].post(STATE, json=only_sells)
        assert reply.json()["trading_state"] == "REDUCING"


async def test_an_order_does_not_outlive_a_stop_that_its_account_missed(opened: Open) -> None:
    """The company went back to one account, stopped, started, and has several again."""
    async with opened() as company:
        await company.give_own_accounts()
        order = await buy(company["ravi"])
        reply = await company["asha"].post(CHOICE, json=OWN_ACCOUNTS | {"own_accounts": False})
        assert reply.status_code == 200
        await company.settled()
        for name, state in (("mira", "HALTED"), ("asha", "ACTIVE")):
            reply = await company[name].post(STATE, json={"state": state, "reason": "x"})
            assert reply.json()["trading_state"] == state
        await company["ravi"].next_session()
        await company.give_own_accounts()
        his = await account(company["ravi"])
        assert [(o["id"], o["reason_code"]) for o in his["orders"]] == [
            (order["id"], "TRADING_HALTED")
        ]
        assert (his["positions"], his["trading_state"]) == ([], "ACTIVE")
        # Once is enough: what they order from here on waits as usual.
        mine = await buy(company["ravi"], 2)
        await asyncio.sleep(0.3)
        assert (await account(company["ravi"]))["orders"][0]["id"] == mine["id"]
        assert (await account(company["ravi"]))["orders"][0]["status"] == "OPEN"


async def test_nor_a_stop_of_the_server(
    connect: Connect, logins: dict[str, str], tmp_path: Path
) -> None:
    core = partial(FleetProcess, logins["harness_core"], tmp_path / "run")
    async with desk(connect, core) as company:
        assert company.core is not None
        await company.give_own_accounts()
        order = await buy(company["ravi"])
        shared = OWN_ACCOUNTS | {"own_accounts": False}
        assert (await company["asha"].post(CHOICE, json=shared)).status_code == 200
        await company.settled()
        assert await asyncio.to_thread(ask, company.core.folder, "All of it")
        go = {"state": "ACTIVE", "reason": "Go on"}
        assert (await company["asha"].post(STATE, json=go)).status_code == 200
        await company.give_own_accounts()
        his = (await account(company["ravi"]))["orders"]
        assert [(o["id"], o["reason_code"]) for o in his] == [(order["id"], "TRADING_HALTED")]


async def test_a_start_that_the_halt_file_refuses_starts_nothing(
    connect: Connect, logins: dict[str, str], tmp_path: Path
) -> None:
    core = partial(FleetProcess, logins["harness_core"], tmp_path / "run")
    async with desk(connect, core) as company:
        assert company.core is not None
        await company.give_own_accounts()
        assert (await company["mira"].post(STATE, json=HALT)).status_code == 200
        file = company.core.folder / "HALT"
        file.touch()
        go = {"state": "ACTIVE", "reason": "Go on"}
        assert (await company["asha"].post(STATE, json=go)).status_code == 409
        file.unlink()
        late = await company.add("nina", Role.TRADER)  # follows the company and nothing else
        assert (await buy(late))["reason_code"] == "TRADING_HALTED"
        assert (await company["asha"].post(STATE, json=go)).status_code == 200


async def test_a_start_that_comes_after_a_new_stop_starts_no_account(opened: Open) -> None:
    """An admin starts the company, and someone stops it again before the account is reached."""
    async with opened() as company:
        await company.give_own_accounts()
        users = company.client.services.logins.users
        asha = await users.find("asha")
        assert asha is not None
        assert (await company["mira"].post(STATE, json=HALT)).status_code == 200
        admin = Sender(kind="session", role=Role.ADMIN, user="asha", user_id=asha.id, fresh=True)
        key = await company.key("asha")
        with acting_as(admin.caller()), pytest.raises(ApiError, match="stopped again") as refused:
            if company.core is None:
                await company.client.services.papers.open(key).set_trading_state("ACTIVE", "Go")
            else:
                go = Request(command=SetTradingState(state="ACTIVE", reason="Go"), sender=admin)
                await company.core.fleet._on(key, go)
        assert refused.value.status == 409
        async with company.client.services.sessions() as session:
            saved = await session.scalars(
                text("SELECT state->'trading_state'->>'state' FROM paper_accounts")
            )
            assert set(saved) == {"HALTED"}


async def test_a_start_says_when_only_ones_own_account_is_away(
    connect: Connect, logins: dict[str, str], tmp_path: Path
) -> None:
    """All the others trade again, so the answer can't be that nothing was changed."""
    core = partial(FleetProcess, logins["harness_core"], tmp_path / "run")
    async with desk(connect, core) as company:
        await company.give_own_accounts()
        await company["mira"].post(STATE, json={"state": "HALTED", "reason": "Stop"})
        await _away(company, "asha")
        reply = await company["asha"].post(STATE, json={"state": "ACTIVE", "reason": "Go on"})
        assert (await account(company["mira"]))["trading_state"] == "ACTIVE"
        assert (reply.status_code, reply.json()["error"]["code"]) == (503, "not_writer")
        assert "done for your company" in reply.json()["error"]["message"]


async def test_a_hundred_accounts_come_back_with_matching_books(
    connect: Connect, logins: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    core = partial(FleetProcess, logins["harness_core"], tmp_path / "run", refresh_every=5)
    async with desk(connect, core) as company:
        users = company.client.services.logins.users
        hashed = await users.hashed(PASSWORD)
        async with company.client.services.sessions.begin() as session:  # hashing 97 takes long
            await session.execute(
                text(
                    "INSERT INTO users (id, name, role, password_hash, created_at) "
                    "SELECT md5(n::text), 'trader' || n, 'trader', :hashed, now() "
                    "FROM generate_series(1, 97) n"
                ),
                {"hashed": hashed},
            )
        assert company.core is not None
        await company["asha"].post(CHOICE, json=OWN_ACCOUNTS)
        await company.core.ready(101, 120)
        keys = await company.client.services.papers.known.running()
        assert len(keys) == 101

        async def trade(number: int, key: AccountKey) -> None:
            sender = Sender(kind="session", role=Role.TRADER, user_id=key.owner)
            ticket = OrderTicket(
                symbol=STOCK, side="BUY", quantity=number + 1, client_order_id=f"k{number}"
            )
            assert company.core is not None
            order = await company.core.fleet.submit(
                Request(command=PlaceOrder(ticket=ticket), sender=sender)
            )
            assert order.status == "OPEN", order

        await asyncio.gather(*(trade(n, key) for n, key in enumerate(keys[1:])))
        PROVIDER.next_session()
        await until(partial(_filled, company, 100), 60)
        before = await _books(company, keys)
        assert sorted(before.values()) == [0, *range(1, 101)]

    began = asyncio.get_running_loop().time()
    async with desk(connect, core) as company:
        assert company.core is not None
        await company.core.ready(101, 120)
        took = asyncio.get_running_loop().time() - began
        assert await _books(company, keys) == before
        assert company.core.fleet.not_ready() == 0
        with capsys.disabled():
            print(f"\n101 accounts were ready {took:.1f} s after the start")


async def _filled(company: Desk, count: int) -> bool:
    async with company.client.services.sessions() as session:
        return await session.scalar(text("SELECT count(*) FROM fills")) == count


async def _books(company: Desk, keys: list[AccountKey]) -> dict[str, int]:
    """Shares held by account, once its books are found to match."""
    held = {}
    async with company.client.services.sessions() as session:
        for key in keys:
            account_id = account_id_of(key.organisation, PROVIDER.name, key.own)
            report = await examine(session, account_id)
            assert report.ok, report.differences
            await session.rollback()
            state = await session.scalar(
                text("SELECT state->'positions' FROM paper_accounts WHERE id = :id"),
                {"id": account_id},
            )
            held[account_id] = sum(p["quantity"] for p in state.values())
            await session.rollback()
    return held


# --- what holds for all accounts together ---------------------------------------------------------


async def test_the_accounts_together_stay_under_the_companys_total(opened: Open) -> None:
    """Both orders fit alone. Sent at the same moment, one of them is refused."""
    async with opened() as company:
        prices = company.client.services.provider.raw_closes([STOCK])
        share = Decimal(str(prices[STOCK].iloc[-1]))
        await company.give_own_accounts(max_at_stake=str((share * 150).quantize(Decimal("0.01"))))
        for _ in range(3):
            sent = [buy(company[name], 100) for name in ("asha", "ravi", "mira")]
            orders = await asyncio.gather(*sent)
            taken = [o for o in orders if o["status"] == "OPEN"]
            refused = [o for o in orders if o["reason_code"] == "COMPANY_EXPOSURE"]
            assert (len(taken), len(refused)) == (1, 2), orders
            assert "150" not in refused[0]["reason"]
            for name, order in zip(("asha", "ravi", "mira"), orders, strict=True):
                if order["status"] == "OPEN":
                    await company[name].delete(f"{PAPER}/orders/{order['id']}")
        assert (await buy(company["ravi"], 60))["status"] == "OPEN"
        # Nobody hears how much the others have.
        refused = await buy(company["mira"], 100)
        assert refused["reason_code"] == "COMPANY_EXPOSURE"
        assert "60" not in refused["reason"]
        assert (await buy(company["mira"], 60))["status"] == "OPEN"

        more = OWN_ACCOUNTS | {"max_at_stake": "99999999"}
        assert (await company["asha"].post(CHOICE, json=more)).status_code == 200
        assert (await buy(company["mira"], 100))["status"] == "OPEN"


async def test_no_buy_after_the_companys_loss(opened: Open) -> None:
    async with opened() as company:
        await company.give_own_accounts(max_day_loss="0.01")
        order = await buy(company["ravi"], 10)  # the charges alone are a loss
        assert order["status"] == "OPEN"
        await company["ravi"].next_session()
        account_id = await company.account_id("ravi")

        async def saved() -> bool:
            """The total goes by what is saved. The reader has worked the fill out before that."""
            async with company.client.services.sessions() as session:
                query = text("SELECT day_loss FROM paper_accounts WHERE id = :id")
                return bool(await session.scalar(query, {"id": account_id}))

        await until(saved)
        refused = await buy(company["mira"])
        assert refused["reason_code"] == "COMPANY_DAILY_LOSS"
        ravi = await account(company["ravi"])
        assert ravi["trading_state"] == "ACTIVE"
        # What only gets smaller goes on, once the shares have settled.
        await company["ravi"].next_session()
        sell = {"symbol": STOCK, "side": "SELL", "quantity": 10}
        assert (await company["ravi"].post(f"{PAPER}/orders", json=sell)).json()["status"] == "OPEN"


async def test_the_limits_are_one_set_for_the_company(opened: Open) -> None:
    async with opened() as company:
        asha = company["asha"]
        limits = (await account(asha))["limits"] | {"max_order_value": "50000"}
        first = await asha.post(LIMITS, json={"limits": limits, "reason": "Before"})
        assert first.json()["limits"]["version"] == 2
        await company.give_own_accounts()
        for name in ("asha", "ravi", "mira", "vik"):
            assert (await account(company[name]))["limits"] == first.json()["limits"]

        tighter = first.json()["limits"] | {"max_order_value": "150"}
        change = {"limits": tighter, "reason": "Smaller orders"}
        done = await asha.post(LIMITS, json=change)
        assert (done.status_code, done.json()["limits"]["version"]) == (200, 3), done.text
        for name in ("ravi", "mira", "vik"):
            assert (await account(company[name]))["limits"] == done.json()["limits"]
        assert (await buy(company["ravi"], 100))["reason_code"] == "MAX_ORDER_VALUE"
        late = await company.add("nina", Role.TRADER)
        assert (await account(late))["limits"] == done.json()["limits"]

        old = await asha.post(LIMITS, json={"limits": limits, "reason": "From an old screen"})
        assert old.status_code == 409 and "version 3" in old.text
        same = await asha.post(LIMITS, json={"limits": done.json()["limits"], "reason": "Again"})
        assert same.json()["limits"]["version"] == 3


async def test_the_company_starts_with_the_stop_of_its_shared_account(opened: Open) -> None:
    async with opened() as company:
        stop = {"state": "HALTED", "reason": "Not today"}
        await company["mira"].post(STATE, json=stop)
        await company.give_own_accounts()
        for name in ("asha", "ravi", "vik"):
            assert (await account(company[name]))["trading_state_reason"] == "Not today"
        assert (await buy(company["ravi"]))["reason_code"] == "TRADING_HALTED"


async def test_an_account_with_a_loss_of_its_own_stays_stopped(opened: Open) -> None:
    """An admin starts the company again. That doesn't lift another account over its own limit."""
    async with opened() as company:
        asha = company["asha"]
        limits = (await account(asha))["limits"] | {"max_daily_loss": "0.01"}
        await asha.post(LIMITS, json={"limits": limits, "reason": "x"})
        await company.give_own_accounts()
        await buy(company["ravi"], 10)
        await company["ravi"].next_session()

        account_id = await company.account_id("ravi")

        async def stopped() -> bool:
            """And saved: before that, the reader has worked the loss out and ``core`` not yet."""
            async with company.client.services.sessions() as session:
                query = text("SELECT state FROM paper_accounts WHERE id = :id")
                state = await session.scalar(query.columns(state=JsonColumn), {"id": account_id})
            return bool(state["trading_state"]["state"] == "HALTED")

        await until(stopped)
        assert (await account(company["ravi"]))["trading_state"] == "HALTED"
        assert (await account(company["mira"]))["trading_state"] == "ACTIVE"
        only_sells = {"state": "REDUCING", "reason": "Only sells"}
        reply = await company["mira"].post(STATE, json=only_sells)
        assert reply.json()["trading_state"] == "REDUCING"
        assert (await account(company["vik"]))["trading_state"] == "REDUCING"
        await asyncio.sleep(0.3)
        assert (await account(company["ravi"]))["trading_state"] == "HALTED"
        go = {"state": "ACTIVE", "reason": "All of you"}
        assert (await asha.post(STATE, json=go)).status_code == 200
        assert (await account(company["ravi"]))["trading_state"] == "HALTED"
        assert (await buy(company["mira"]))["status"] == "OPEN"


# --- people come and go ---------------------------------------------------------------------------


async def test_who_has_an_account_and_who_uses_the_shared_one(opened: Open) -> None:
    async with opened(harness_api_token="t" * 32) as company:
        await company.give_own_accounts()
        late = await company.add("nina", Role.VIEWER)
        owner = await sign_in(company.client, None)
        order = await buy(owner, 1)
        script = {"Authorization": f"Bearer {'t' * 32}"}
        shown = await company.client.get(f"{PAPER}/account", headers=script)
        for orders in (shown.json()["orders"], (await account(late))["orders"]):
            assert [o["id"] for o in orders] == [order["id"]]

        users = "/api/v1/users"
        reply = await company["asha"].patch(f"{users}/nina", json={"role": "trader"})
        assert reply.status_code == 200, reply.text
        await company.settled()
        assert (await account(late))["orders"] == []
        mine = await buy(late, 2)
        assert mine["status"] == "OPEN"
        # Still theirs to look at when they may only read again.
        await company["asha"].patch(f"{users}/nina", json={"role": "viewer"})
        assert [o["id"] for o in (await account(late))["orders"]] == [mine["id"]]


async def test_a_trader_without_an_account_never_gets_the_shared_one(opened: Open) -> None:
    async with opened() as company:
        await company.give_own_accounts()
        key = await company.key("ravi")
        async with company.client.services.sessions.begin() as session:
            await session.execute(
                text("UPDATE trader_accounts SET owner_id = 'nobody' WHERE id = :id"),
                {"id": key.own},
            )
        for reply in (
            await company["ravi"].get(f"{PAPER}/account"),
            await company["ravi"].post(
                f"{PAPER}/orders", json={"symbol": STOCK, "side": "BUY", "quantity": 1}
            ),
        ):
            assert (reply.status_code, reply.json()["error"]["code"]) == (503, "unavailable")
        assert (await account(company["vik"]))["orders"] == []


async def test_someone_who_leaves_keeps_a_closed_account_for_the_records(opened: Open) -> None:
    async with opened() as company:
        await company.give_own_accounts()
        waiting = await buy(company["ravi"], 3)
        closing, account_id = await company.key("ravi"), await company.account_id("ravi")
        paper = company.client.services.papers.open(closing)
        assert (await company["asha"].delete("/api/v1/users/ravi")).status_code == 204
        await company.settled()
        assert closing not in await company.client.services.papers.known.running()
        await company["mira"].next_session()
        await asyncio.sleep(0.5)
        async with company.client.services.sessions() as session:
            state = await session.scalar(
                text("SELECT state FROM paper_accounts WHERE id = :id"), {"id": account_id}
            )
        assert (state["positions"], [o["id"] for o in state["orders"]]) == ({}, [waiting["id"]])
        with acting_as(Caller(organisation_id=FIRST_ORGANISATION)), pytest.raises(ApiError) as no:
            await paper.apply(lambda account: account.snapshot(), "account.refresh")
        assert no.value.status == 409
        ready = (await company.client.get("/readyz")).json()
        assert ready["checks"]["accounts"] == "ok"

        # The name goes to someone else, and the account doesn't.
        again = await company.add("ravi", Role.TRADER)
        assert (await account(again))["orders"] == []
        assert (await company.key("ravi")).own != closing.own
        made = await company["asha"].post("/api/v1/admin/export", json={})
        everything = ZipFile(BytesIO(made.content))
        whose = {w["account"]: w for w in json.loads(everything.read("paper/whose.json"))}
        assert (whose[closing.own]["person"], bool(whose[closing.own]["closed_at"])) == (None, True)
        assert {w["person"] for w in whose.values()} == {None, "asha", "mira", "ravi"}
        saved = {a["id"] for a in json.loads(everything.read("paper/account_now.json"))}
        assert account_id in saved
        assert waiting["id"] in everything.read("paper/order_history.json").decode()


async def test_an_order_on_its_way_stays_out_of_the_shared_account(opened: Open) -> None:
    """It was sent while everyone shared one account, and arrives when that is over."""
    async with opened() as company:
        ravi = await company.client.services.logins.users.find("ravi")
        assert ravi is not None
        sender = Sender(kind="session", role=Role.TRADER, user="ravi", user_id=ravi.id)
        ticket = OrderTicket(symbol=STOCK, side="BUY", quantity=1, client_order_id="k")
        with acting_as(sender.caller()):
            found = await company.client.services.papers.mine()
            await company.give_own_accounts()
            with pytest.raises(ApiError, match="account of your own") as refused:
                if company.core is None:
                    await found.place(ticket)
                else:
                    request = Request(command=PlaceOrder(ticket=ticket), sender=sender)
                    await company.core.fleet.first.commands.submit(request)
        assert refused.value.status == 409
        assert (await account(company["vik"]))["orders"] == []


async def test_two_companies_with_accounts_of_their_own(opened: Open) -> None:
    """Neither the total, the stop, the limits nor the log of one has anything of the other."""
    async with opened(more_organisations=True) as company:
        services = company.client.services
        beta = await services.organisations.add("beta", "Beta")
        with acting_as(Caller(organisation_id=beta.id)):
            await services.logins.users.add("bela", Role.ADMIN, PASSWORD)
            await services.logins.users.add("ravi", Role.TRADER, PASSWORD)

        async def of_beta(name: str) -> Client:
            one = client_for(company.client)
            one.headers.update(OWN)
            body = {"name": name, "password": PASSWORD, "organisation": "beta"}
            assert (await one.post("/api/v1/session", json=body)).status_code == 204
            return one

        bela, theirs = await of_beta("bela"), await of_beta("ravi")
        await company.give_own_accounts(max_at_stake="1000000")
        assert (await theirs.get(CHOICE)).json()["own_accounts"] is False
        small = OWN_ACCOUNTS | {"max_at_stake": "50000"}
        assert (await bela.post(CHOICE, json=small)).status_code == 200
        await company.settled()
        assert (await company["vik"].get(CHOICE)).json()["max_at_stake"] == "1000000.00"

        ours = await buy(company["ravi"], 100)
        other = await buy(theirs, 5)
        assert (ours["status"], other["status"]) == ("OPEN", "OPEN")
        for client, order in ((bela, ours), (company["asha"], other)):
            reply = await client.delete(f"{PAPER}/orders/{order['id']}")
            assert reply.status_code == 404
            assert order["id"] not in (await client.get("/api/v1/audit?limit=200")).text

        limits = (await account(bela))["limits"] | {"max_order_value": "150"}
        change = {"limits": limits, "reason": "Smaller orders"}
        assert (await bela.post(LIMITS, json=change)).status_code == 200
        stop = {"state": "HALTED", "reason": "Ours only"}
        assert (await theirs.post(STATE, json=stop)).status_code == 200
        for name in ("asha", "ravi", "mira", "vik"):
            shown = await account(company[name])
            assert (shown["trading_state"], shown["limits"]["version"]) == ("ACTIVE", 1)
        assert (await account(company["ravi"]))["orders"][0]["status"] == "OPEN"
        assert (await verify(services.sessions)).ok


async def test_core_takes_the_account_from_its_rows(
    connect: Connect, logins: dict[str, str], tmp_path: Path
) -> None:
    """The API is trusted to say who asks, and the rows say which account that is."""
    core = partial(FleetProcess, logins["harness_core"], tmp_path / "run")
    async with desk(connect, core) as company:
        assert company.core is not None
        ravi = await company.client.services.logins.users.find("ravi")
        assert ravi is not None
        ticket = OrderTicket(symbol=STOCK, side="BUY", quantity=1, client_order_id="k")
        sender = Sender(kind="session", role=Role.TRADER, user_id=ravi.id)
        request = Request(command=PlaceOrder(ticket=ticket), sender=sender)
        await company.core.fleet.submit(request)
        assert len((await account(company["vik"]))["orders"]) == 1  # shared until an admin says so
        await company.give_own_accounts()
        await company.core.fleet.submit(request)
        assert len((await account(company["ravi"]))["orders"]) == 1
        assert len((await account(company["vik"]))["orders"]) == 1
        stranger = request.model_copy(
            update={"sender": sender.model_copy(update={"user_id": "f" * 32})}
        )
        with pytest.raises(ApiError, match="no practice account"):
            await company.core.fleet.submit(stranger)
        # The last lock, for a mistake in our own code.
        paper = company.client.services.papers.open(await company.key("ravi"))
        mira = await company.key("mira")
        hers = Caller("session", user_id=mira.owner)
        with acting_as(hers), pytest.raises(RuntimeError, match="another trader"):
            await paper.snapshot()


def test_the_ids() -> None:
    own = account_id_of("b" * 32, "market_store", "0" * 12)
    assert len(own) <= 64 and is_own(own) and organisation_of(own) == "b" * 32
    first = account_id_of(FIRST_ORGANISATION, "synthetic", "0" * 12)
    assert (is_own(first), organisation_of(first)) == (True, FIRST_ORGANISATION)
    for shared in (
        account_id_of(FIRST_ORGANISATION, "synthetic"),
        account_id_of("b" * 32, "synthetic"),
    ):
        assert not is_own(shared)


async def test_only_an_admin_who_just_signed_in_chooses(opened: Open) -> None:
    async with opened() as company:
        assert (await company["ravi"].post(CHOICE, json=OWN_ACCOUNTS)).status_code == 403
        for bad in (
            {"max_at_stake": "0"},
            {"max_day_loss": "-1"},
            {"max_at_stake": True},
            {"max_at_stake": "1.005"},
            {"organisation": "b" * 32},
        ):
            reply = await company["asha"].post(CHOICE, json=OWN_ACCOUNTS | bad)
            assert reply.status_code == 422, bad
        assert (await company["vik"].get(CHOICE)).json()["own_accounts"] is False
