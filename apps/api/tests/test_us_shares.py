"""The switch that gives a company made-up US shares, and what the app shows with it."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest
from api_support import PROVIDER, Client, Connect
from auth.test_auth_roles import code, make_logins_old, people, sign_in
from harness.calendar import IST
from harness.domain import US_EXCHANGES
from harness.testing import SessionClock
from harness_api.context import Caller, set_caller
from harness_api.core.recovery import Recovery
from harness_api.core.repository import Repository
from harness_api.db import AuditRow, OrganisationRow, create_engine, create_sessions, migrate
from harness_api.us_shares import UsShares
from sqlalchemy import select, update
from test_organisations import SETTINGS, two
from test_paper_api import SECRET, CoreProcess

SWITCH = "/api/v1/company-settings/us-shares"
ACCOUNT, ORDERS = "/api/v1/paper/account", "/api/v1/paper/orders"
RESET = "/api/v1/paper/reset"
US, INDIAN = "NYSE:HARBYLUX", "ZELQORA"
D = Decimal


@pytest.fixture(autouse=True)
def opened(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("US_SAMPLE_MARKET", "true")


@pytest.fixture
async def desk(connect: Connect) -> AsyncIterator[Client]:
    """This machine without a login is an admin. The company has US shares."""
    async with connect() as client:
        assert (await client.post(SWITCH, json={"on": True})).json()["on"] is True
        yield client


async def buy(client: Client, symbol: str, quantity: int = 10, **more: Any) -> dict[str, Any]:
    ticket = {"symbol": symbol, "side": "BUY", "quantity": quantity} | more
    reply = await client.post(ORDERS, json=ticket)
    assert reply.status_code == 200, reply.text
    order: dict[str, Any] = reply.json()
    return order


async def close_of(client: Client, symbol: str) -> Decimal:
    return D(str((await client.get(f"/api/v1/market/bars/{symbol}")).json()["bars"][-1]["close"]))


# --- the switch -------------------------------------------------------------------------------


async def test_it_is_off_until_an_admin_who_just_logged_in_turns_it_on(connect: Connect) -> None:
    async with connect(**SETTINGS) as client:
        who = await people(client)
        for one in who.values():
            shown = (await one.get(SWITCH)).json()
            assert shown == {"on": False, "available": True, "why_not": None}
        for role in ("trader", "viewer"):
            assert code(await who[role].post(SWITCH, json={"on": True})) == (403, "forbidden")
        for wrong in ({}, {"on": "yes"}, {"on": 1}, {"on": True, "more": 1}):
            assert code(await who["admin"].post(SWITCH, json=wrong)) == (422, "invalid_request")
        for _ in range(2):  # the second one changes nothing, and is no entry
            assert (await who["admin"].post(SWITCH, json={"on": True})).json()["on"] is True
        assert (await who["viewer"].get(SWITCH)).json()["on"] is True
        async with client.services.sessions() as session:
            query = select(AuditRow).where(AuditRow.action == "organisation.us_shares")
            (entry,) = await session.scalars(query)
        assert (entry.before, entry.after) == ('{"on":false}', '{"on":true}')
        await make_logins_old(client)
        assert (await who["admin"].post(SWITCH, json={"on": False})).status_code == 403


async def test_it_stays_off_where_the_server_has_no_us_market(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("US_SAMPLE_MARKET")
    async with connect() as client:
        shown = (await client.get(SWITCH)).json()
        assert (shown["on"], shown["available"]) == (False, False)
        assert "US_SAMPLE_MARKET=true" in shown["why_not"]
        refused = await client.post(SWITCH, json={"on": True})
        assert code(refused) == (409, "conflict")
        assert (await client.get(SWITCH)).json()["on"] is False


async def test_the_server_alone_opens_nothing(connect: Connect) -> None:
    """``US_SAMPLE_MARKET`` is on, and nobody pressed the switch: the app is as it was."""
    async with connect() as client:
        account = (await client.get(ACCOUNT)).json()
        assert account["total"] is None
        assert [b["currency"] for b in account["balances"]] == ["INR"]
        for path in ("market/instruments", "market/search?q=harbylux", "market/markets"):
            answer = await client.get(f"/api/v1/{path}")
            assert answer.status_code == 200
            for word in (*US_EXCHANGES, "HARBYLUX", "USD"):
                assert word not in answer.text, path
        assert (await client.get(f"/api/v1/market/bars/{US}")).status_code == 404
        reply = await client.post(ORDERS, json={"symbol": US, "side": "BUY", "quantity": 1})
        assert reply.status_code != 200 or reply.json()["status"] == "REJECTED"
        said = str(await client.ask(f"buy 10 {US}"))
        assert "'ok': True" not in said and "$" not in said
        # What an AI model is told that it can do.
        for tool in (await client.get("/api/v1/tools")).json()["tools"]:
            assert not [word for word in (*US_EXCHANGES, "USD") if word in str(tool)], tool["name"]


async def test_one_companys_switch_shows_nothing_to_another(connect: Connect) -> None:
    """Also what one of them has just asked for, which the server keeps for a while."""
    async with two(connect) as (first, other):
        assert (await first.post(SWITCH, json={"on": True})).json()["on"] is True
        assert (await other.get(SWITCH)).json()["on"] is False
        for path in ("instruments", "search?q=harbylux", f"listings?symbols={US}", "markets"):
            assert "HARBYLUX" in (seen := (await first.get(f"/api/v1/market/{path}")).text) or (
                "NYSE" in seen
            )
            hidden = (await other.get(f"/api/v1/market/{path}")).text
            assert "HARBYLUX" not in hidden and "NYSE" not in hidden, path
        assert (await first.get(f"/api/v1/market/bars/{US}")).status_code == 200
        assert (await other.get(f"/api/v1/market/bars/{US}")).status_code == 404
        assert (await other.get(ACCOUNT)).json()["total"] is None


# --- what there is to see ---------------------------------------------------------------------


async def test_lists_search_and_charts_have_them(desk: Client) -> None:
    listed = (await desk.get("/api/v1/market/instruments")).json()["instruments"]
    symbols = [each["symbol"] for each in listed]
    abroad = [s for s in symbols if s.partition(":")[0] in US_EXCHANGES]
    assert US in abroad and symbols[-len(abroad) :] == abroad  # after every Indian one
    assert {each["exchange"] for each in listed} == {"NSE", "BSE", *US_EXCHANGES}

    for asked in ("harbylux", "NYSE:HARBYLUX", "nyse harb"):
        found = (await desk.get("/api/v1/market/search", params={"q": asked})).json()["results"]
        assert (found[0]["symbol"], found[0]["exchange"]) == (US, "NYSE"), asked
    looked_up = (await desk.get(f"/api/v1/market/listings?symbols={US},{INDIAN}")).json()
    assert [each["symbol"] for each in looked_up["listings"]] == [US, INDIAN]

    chart = (await desk.get(f"/api/v1/market/bars/{US}?days=30")).json()
    assert (chart["currency"], chart["interval"]) == ("USD", "1d")
    assert chart["meta"]["synthetic"] is True and len(chart["bars"]) > 15
    home = (await desk.get(f"/api/v1/market/bars/{INDIAN}?days=30")).json()
    assert home["currency"] == "INR"
    for path in (f"{US}?interval=5m", "NYSE:NOTHING", f"NYSE:{INDIAN}"):
        assert (await desk.get(f"/api/v1/market/bars/{path}")).status_code == 404, path

    # Measures and lists of Indian shares stay Indian.
    for path in ("market/screener?limit=5000", "market/overview", "leads"):
        assert "HARBYLUX" not in (await desk.get(f"/api/v1/{path}")).text, path


@pytest.mark.parametrize(
    ("now", "india", "new_york"),
    [
        # Noon in India on a Wednesday. New York opens at 20:00 that evening.
        (
            "2026-11-25T12:00",
            ("open", None, "2026-11-26T09:15"),
            ("closed", None, "2026-11-25T20:00"),
        ),
        # Thanksgiving: New York is shut and opens on Friday.
        (
            "2026-11-26T21:00",
            ("closed", None, "2026-11-27T09:15"),
            ("closed", "Thanksgiving Day", "2026-11-27T20:00"),
        ),
        # A holiday in India, with New York open.
        (
            "2026-11-24T21:00",
            ("closed", "HOLIDAY", "2026-11-25T09:15"),
            ("open", None, "2026-11-25T20:00"),
        ),
        # In summer New York opens an hour earlier.
        (
            "2026-07-15T19:30",
            ("closed", None, "2026-07-16T09:15"),
            ("open", None, "2026-07-16T19:00"),
        ),
    ],
)
async def test_the_markets_say_what_they_are_doing(
    database_url: str, now: str, india: tuple[Any, ...], new_york: tuple[Any, ...]
) -> None:
    engine = create_engine(database_url)
    await migrate(engine)
    async with engine.begin() as connection:
        await connection.execute(update(OrganisationRow).values(us_shares=True))
    at = datetime.fromisoformat(now).replace(tzinfo=IST)
    set_caller(Caller())
    found = await UsShares(create_sessions(engine), PROVIDER, lambda: at).markets()
    await engine.dispose()
    assert [m.code for m in found] == ["NSE", "BSE", "NYSE", "NASDAQ"]
    assert [m.currency for m in found] == ["INR", "INR", "USD", "USD"]
    for market in found:
        state, holiday, opens = india if market.country == "IN" else new_york
        assert market.state == state, market
        assert market.opens_at is not None
        assert market.opens_at.astimezone(IST).isoformat()[:16] == opens, market
        assert (market.closes_at is not None) == (state == "open")
        if holiday == "HOLIDAY":
            assert market.holiday
        else:
            assert market.holiday == holiday


# --- one account in both ----------------------------------------------------------------------


async def test_one_account_buys_in_both_and_each_share_has_its_currency(desk: Client) -> None:
    before = (await desk.get(ACCOUNT)).json()
    assert [(b["currency"], b["cash"]) for b in before["balances"]] == [
        ("INR", "1000000.00"),
        ("USD", "10000.00"),
    ]
    home, abroad = await buy(desk, INDIAN), await buy(desk, US)
    assert (home["currency"], abroad["currency"]) == ("INR", "USD")
    assert (home["status"], abroad["status"]) == ("OPEN", "OPEN")
    after = await desk.next_session()
    assert {o["symbol"]: o["status"] for o in after["orders"]} == dict.fromkeys(
        (INDIAN, US), "COMPLETE"
    )
    held = {p["symbol"]: p for p in after["positions"]}
    assert (held[INDIAN]["currency"], held[US]["currency"]) == ("INR", "USD")
    assert held[INDIAN]["priced_on"] is None and held[US]["priced_on"]
    rupees, dollars = after["balances"]
    assert after["equity"] == rupees["equity"]  # as before there were dollars
    (rate,) = after["total"]["rates"]
    assert rate["synthetic"] is True
    in_all = D(rupees["equity"]) + D(dollars["equity"]) * D(rate["rate"])
    assert abs(D(after["total"]["equity"]) - in_all) <= D("0.02")
    curve = (await desk.get("/api/v1/paper/performance")).json()
    assert abs(curve["total_return"]["value"] or 0) < 0.01  # the dollars are no profit


@pytest.mark.parametrize("symbol", ["NYSE:BRK.B", "NYSE:", "NASDAQ:A B"])
async def test_a_name_that_no_us_share_can_have_is_an_unknown_one(
    desk: Client, symbol: str
) -> None:
    for more in ({}, {"order_type": "LIMIT", "price": "50"}):
        ticket = {"symbol": symbol, "side": "BUY", "quantity": 1} | more
        assert code(await desk.post(ORDERS, json=ticket)) == (404, "unknown_symbol")


async def test_the_stop_button_stops_both(desk: Client) -> None:
    for symbol in (INDIAN, US):
        assert (await buy(desk, symbol))["status"] == "OPEN"
    stopped = await desk.post(
        "/api/v1/paper/kill-switch", json={"engaged": True, "reason": "Enough"}
    )
    assert stopped.status_code == 200, stopped.text
    account = (await desk.get(ACCOUNT)).json()
    assert account["trading_state"] == "HALTED"
    assert {o["symbol"]: o["status"] for o in account["orders"]} == dict.fromkeys(
        (INDIAN, US), "CANCELLED"
    )
    for symbol in (INDIAN, US):
        assert (await buy(desk, symbol))["reason_code"] == "TRADING_HALTED"
    assert (await desk.next_session())["positions"] == []


async def test_switched_off_again_the_us_share_stays_and_waits(desk: Client) -> None:
    await buy(desk, US)
    held = await desk.next_session()
    waiting = await buy(desk, US)
    home = await buy(desk, INDIAN)
    assert (await desk.post(SWITCH, json={"on": False})).json()["on"] is False
    account = (await desk.get(ACCOUNT)).json()
    orders = {o["id"]: (o["status"], o["reason_code"]) for o in account["orders"]}
    assert orders[waiting["id"]] == ("CANCELLED", "NOT_TRADABLE")
    assert orders[home["id"]][0] == "OPEN"
    assert [p["symbol"] for p in account["positions"]] == [US]
    assert account["balances"][1]["cash"] == held["balances"][1]["cash"]
    later = await desk.next_session()  # the Indian side goes on
    assert {p["symbol"] for p in later["positions"]} == {US, INDIAN}
    assert (await desk.post(SWITCH, json={"on": True})).json()["on"] is True
    sold = await buy(desk, US, side="SELL")
    assert sold["status"] == "OPEN"
    done = await desk.next_session()
    assert {p["symbol"] for p in done["positions"]} == {INDIAN}
    assert done["balances"][1]["starting_cash"] == "10000.00"  # no second gift


async def test_the_chat_drafts_an_indian_order_after_the_switch_goes_off(desk: Client) -> None:
    await buy(desk, US)
    assert (await desk.post(SWITCH, json={"on": False})).json()["on"] is False
    (drafted,) = [e[1] for e in await desk.ask(f"buy 10 {INDIAN}") if e[0] == "tool_end"]
    assert drafted["ok"] is True, drafted


async def test_a_reset_starts_with_dollars_again(desk: Client) -> None:
    await buy(desk, US)
    await desk.next_session()
    again: dict[str, Any] = {"starting_cash": "200000", "reason": "A new plan"}
    for given, cash in (({}, "10000.00"), ({"starting_dollars": "2500.50"}, "2500.50")):
        account = (await desk.post(RESET, json=again | given)).json()
        assert account["balances"][1]["cash"] == cash
        assert (account["cash"], account["positions"]) == ("200000.00", [])
    for wrong in ("-1", "1000000.01", "0.001", True):
        reply = await desk.post(RESET, json=again | {"starting_dollars": wrong})
        assert reply.status_code == 422, wrong
    await desk.post(SWITCH, json={"on": False})
    reply = await desk.post(RESET, json=again | {"starting_dollars": "5"})
    assert code(reply) == (409, "conflict") and "Nothing was reset" in reply.text


async def test_no_dollars_for_a_company_without_the_switch(connect: Connect) -> None:
    async with connect(**SETTINGS) as client:
        owner = await sign_in(client)
        body = {"starting_cash": "200000", "starting_dollars": "5", "reason": "x"}
        assert code(await owner.post(RESET, json=body)) == (409, "conflict")
        body.pop("starting_dollars")
        assert (await owner.post(RESET, json=body)).json()["total"] is None


async def test_core_writes_the_same(database_url: str, connect: Connect) -> None:
    """The command for a reset carries the dollars, and ``core`` asks for the switch itself."""
    process = CoreProcess(database_url)
    paper = process.core.paper
    us = UsShares(create_sessions(process._engine), PROVIDER, SessionClock(PROVIDER))
    paper._rates, paper._abroad = us.rates, us.open_to
    await process.start()
    paper.repository = Repository(paper.account_id)
    await Recovery(paper).run()
    async with connect(core=process, core_url="http://core.test", core_secret=SECRET) as client:
        assert (await client.post(SWITCH, json={"on": True})).json()["on"] is True
        assert (await buy(client, US))["status"] == "OPEN"
        body = {"starting_cash": "200000", "starting_dollars": "700", "reason": "x"}
        account = (await client.post(RESET, json=body)).json()
        assert [b["cash"] for b in account["balances"]] == ["200000.00", "700.00"]
    await process.stop()


# --- the chat ---------------------------------------------------------------------------------


async def test_the_chat_speaks_of_dollars(desk: Client) -> None:
    events = await desk.ask(f"buy 10 {US}")
    (draft,) = [e[1]["result"]["data"]["draft"] for e in events if e[0] == "tool_end"]
    assert (draft["ticket"]["symbol"], draft["currency"]) == (US, "USD")
    text = "".join(e[1].get("text", "") for e in events)
    cost = D(draft["estimated_value"])
    assert abs(cost / (10 * await close_of(desk, US)) - 1) < D("0.01")
    assert f"about ${cost:,.2f} plus $" in text and "₹" not in text, text
    (waiting,) = (await desk.get("/api/v1/paper/drafts")).json()["drafts"]
    assert waiting["currency"] == "USD"
    path = f"/api/v1/paper/drafts/{draft['id']}/confirm"
    placed = (await desk.post(path, json={"draft_hash": draft["draft_hash"]})).json()
    assert (placed["currency"], placed["status"]) == ("USD", "OPEN")

    events = await desk.ask("show my portfolio")
    text = "".join(e[1].get("text", "") for e in events)
    assert "$10,000.00" in text and "A dollar counts as ₹" in text

    history = {"arguments": {"symbol": US, "days": 30}}
    said = (await desk.post("/api/v1/tools/get_price_history", json=history)).json()
    assert f"closed at ${await close_of(desk, US):,.2f}" in said["summary"]
    listed = {"arguments": {"query": "harbylux"}}
    assert US in (await desk.post("/api/v1/tools/list_instruments", json=listed)).text
