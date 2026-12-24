"""Saved layouts: each person has their own, on every computer they sign in from."""

from __future__ import annotations

from typing import Any

import pytest
from api_support import Client, Connect, client_for
from harness_api.db import LayoutRow, WatchlistRow, WorkspaceRow
from sqlalchemy import select

PASSWORD = "correct horse battery"
LAYOUTS = "/api/v1/preferences/layouts"
OWN = {"Origin": "http://localhost"}


def layout(name: str = "Morning", **changes: Any) -> dict[str, Any]:
    return {
        "version": 1,
        "name": name,
        "panels": ["watchlist", "orders"],
        "sizes": {"columns": {"left": 19.5, "centre": 57.5, "right": 23}},
        "chart": {"timeframe": "15m", "style": "line", "indicators": {"rsi": False}},
        "sections": {"left": ["movers", "markets"], "dock": ["orders"]},
    } | changes


async def sign_in(client: Client, name: str | None = None) -> Client:
    """A new computer, signed in."""
    computer = client_for(client)
    body = {"password": PASSWORD} | ({"name": name} if name else {})
    reply = await computer.post("/api/v1/session", json=body, headers=OWN)
    assert reply.status_code == 204, reply.text
    computer.headers.update(OWN)
    return computer


async def add_user(owner: Client, name: str, role: str) -> None:
    person = {"name": name, "role": role, "password": PASSWORD, "temporary": False}
    assert (await owner.post("/api/v1/users", json=person)).status_code == 201


async def names(client: Client) -> list[str]:
    return [item["name"] for item in (await client.get(LAYOUTS)).json()["layouts"]]


async def test_a_layout_made_on_one_computer_opens_on_another(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        first, second = await sign_in(client), await sign_in(client)
        assert (await first.post(LAYOUTS, json=layout())).json() == layout()
        assert (await second.get(LAYOUTS)).json() == {"layouts": [layout()]}


async def test_a_layout_from_before_there_were_sections_can_be_saved(connect: Connect) -> None:
    old = {name: value for name, value in layout().items() if name != "sections"}
    async with connect(harness_password=PASSWORD) as client:
        person = await sign_in(client)
        assert (await person.post(LAYOUTS, json=old)).json() == old | {"sections": None}
        crowded = layout(sections={"dock": ["news"] * 51})
        assert (await person.post(LAYOUTS, json=crowded)).status_code == 422


async def test_each_person_sees_and_changes_only_their_own(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client)
        await add_user(owner, "asha", "admin")
        await add_user(owner, "ravi", "trader")
        asha, ravi = await sign_in(client, "asha"), await sign_in(client, "ravi")
        for person, name in ((owner, "Owner's"), (asha, "Asha's"), (ravi, "Ravi's")):
            assert (await person.post(LAYOUTS, json=layout(name))).status_code == 200
        assert await names(owner) == ["Owner's"]
        assert await names(ravi) == ["Ravi's"]
        # Not even an admin reaches another person's.
        gone = await asha.delete(LAYOUTS, params={"name": "Ravi's"})
        assert (gone.status_code, gone.json()["error"]["code"]) == (404, "not_found")
        assert await names(ravi) == ["Ravi's"]


async def test_a_new_user_never_gets_what_an_earlier_one_left(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client)
        await add_user(owner, "asha", "admin")
        await add_user(owner, "ravi", "trader")
        await (await sign_in(client, "ravi")).post(LAYOUTS, json=layout())
        assert (await owner.delete("/api/v1/users/ravi")).status_code == 204
        await add_user(owner, "ravi", "trader")
        assert await names(await sign_in(client, "ravi")) == []
        async with client.services.sessions() as session:
            assert (await session.scalars(select(LayoutRow))).all() == []


async def test_a_viewer_can_read_and_not_save(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client)
        await add_user(owner, "asha", "admin")
        await add_user(owner, "vera", "viewer")
        vera = await sign_in(client, "vera")
        assert await names(vera) == []
        assert (await vera.post(LAYOUTS, json=layout())).status_code == 403


async def test_the_same_name_replaces_whatever_its_capitals(client: Client) -> None:
    await client.post(LAYOUTS, json=layout("Morning"))
    await client.post(LAYOUTS, json=layout("Evening"))
    await client.post(LAYOUTS, json=layout("MORNING", panels=["heatmap"]))
    saved = (await client.get(LAYOUTS)).json()["layouts"]
    # A panel this version doesn't know is kept, and the screen says that it skips it.
    assert [(item["name"], item["panels"]) for item in saved] == [
        ("Evening", ["watchlist", "orders"]),
        ("MORNING", ["heatmap"]),
    ]
    assert (await client.delete(LAYOUTS, params={"name": "morning"})).status_code == 204
    assert await names(client) == ["Evening"]
    assert (await client.delete(LAYOUTS, params={"name": "morning"})).status_code == 404


async def test_there_is_room_for_thirty(client: Client) -> None:
    for number in range(30):
        assert (await client.post(LAYOUTS, json=layout(f"No {number}"))).status_code == 200
    full = await client.post(LAYOUTS, json=layout("One more"))
    assert full.status_code == 409 and "Delete one first" in full.json()["error"]["message"]
    assert (await client.post(LAYOUTS, json=layout("no 7"))).status_code == 200
    assert len(await names(client)) == 30


@pytest.mark.parametrize(
    "changes",
    [
        {"version": 2},
        {"name": ""},
        {"name": " Morning"},
        {"name": "a\u0000b"},
        {"name": "x" * 61},
        {"panels": ["a\u0000"]},
        {"panels": ["news"] * 51},
        {"sizes": {"columns": {"left": 101}}},
        {"sizes": {"columns": {str(part): 1 for part in range(21)}}},
        {"chart": {"timeframe": "2d", "style": None, "indicators": {}}},
        {"symbol": "ZELQORA"},
    ],
)
async def test_refuses_what_is_not_a_layout(client: Client, changes: dict[str, Any]) -> None:
    reply = await client.post(LAYOUTS, json=layout(**changes))
    assert (reply.status_code, reply.json()["error"]["code"]) == (422, "invalid_request")
    assert await names(client) == []


WATCHLIST = "/api/v1/preferences/watchlist"


async def test_a_watchlist_follows_its_person_to_another_computer(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client)
        await add_user(owner, "asha", "admin")
        await add_user(owner, "ravi", "viewer")
        first, second = await sign_in(client, "ravi"), await sign_in(client, "ravi")
        assert (await first.get(WATCHLIST)).json() == {"symbols": None, "version": 0}
        mine = {"symbols": ["TCS", "BSE:INFY", "TCS"], "version": 0}
        saved = {"symbols": ["TCS", "BSE:INFY"], "version": 1}
        assert (await first.post(WATCHLIST, json=mine)).json() == saved
        assert (await second.get(WATCHLIST)).json() == saved
        for other in (owner, await sign_in(client, "asha")):
            assert (await other.get(WATCHLIST)).json()["symbols"] is None


async def test_a_computer_cannot_undo_what_another_changed(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        person = await sign_in(client)
        for version in (0, 1):
            body = {"symbols": ["TCS"], "version": version}
            assert (await person.post(WATCHLIST, json=body)).status_code == 200
        for old in (0, 1, 9):
            body = {"symbols": ["INFY"], "version": old}
            assert (await person.post(WATCHLIST, json=body)).status_code == 409
        assert (await person.get(WATCHLIST)).json() == {"symbols": ["TCS"], "version": 2}
        # An empty list is a list too, and not the same as none.
        body = {"symbols": [], "version": 2}
        assert (await person.post(WATCHLIST, json=body)).json() == {"symbols": [], "version": 3}


@pytest.mark.parametrize("symbols", [["=1+1"], ["tcs"], [""], ["A"] * 501])
async def test_a_watchlist_holds_only_symbols(client: Client, symbols: list[str]) -> None:
    reply = await client.post(WATCHLIST, json={"symbols": symbols, "version": 0})
    assert reply.status_code == 422


async def test_a_removed_user_leaves_no_watchlist(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client)
        await add_user(owner, "asha", "admin")
        await add_user(owner, "ravi", "viewer")
        ravi = await sign_in(client, "ravi")
        await ravi.post(WATCHLIST, json={"symbols": ["TCS"], "version": 0})
        assert (await owner.delete("/api/v1/users/ravi")).status_code == 204
        async with client.services.sessions() as session:
            assert (await session.scalars(select(WatchlistRow))).all() == []


WORKSPACE = "/api/v1/preferences/workspace"


def workspace(**changes: Any) -> dict[str, Any]:
    return {
        "arrangement": {
            "sections": {"left": ["movers"], "centre": ["chart"], "dock": ["orders"]},
            "sizes": {"columns": {"left": 30, "centre": 70}},
        },
        "columns": {"screener": ["last", "sector"]},
        "watchlists": [{"name": "Banks", "symbols": ["HDFCBANK", "BSE:SBIN"]}],
        "screens": [
            {
                "name": "Cheap banks",
                "exchange": "NSE",
                "text": "",
                "sector": "Banks",
                "presets": ["oversold"],
                "sort": "rsi_14",
                "descending": False,
            }
        ],
    } | changes


async def test_a_workspace_follows_its_person_and_nobody_else(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client)
        await add_user(owner, "asha", "admin")
        await add_user(owner, "ravi", "viewer")
        first, second = await sign_in(client, "ravi"), await sign_in(client, "ravi")
        assert (await first.get(WORKSPACE)).json() == {"workspace": None, "version": 0}
        saved = await first.post(WORKSPACE, json={"workspace": workspace(), "version": 0})
        assert saved.json() == {"workspace": workspace(), "version": 1}
        assert (await second.get(WORKSPACE)).json() == saved.json()
        for other in (owner, await sign_in(client, "asha")):
            assert (await other.get(WORKSPACE)).json()["workspace"] is None
        # The second computer changes what the first has not seen.
        newer = {"workspace": workspace(screens=[]), "version": 1}
        assert (await second.post(WORKSPACE, json=newer)).json()["version"] == 2
        for version in (0, 1):
            late = await first.post(WORKSPACE, json={"workspace": workspace(), "version": version})
            assert (late.status_code, late.json()["error"]["code"]) == (409, "conflict")
        assert (await owner.delete("/api/v1/users/ravi")).status_code == 204
        async with client.services.sessions() as session:
            assert (await session.scalars(select(WorkspaceRow))).all() == []


LIST = {"name": "Banks", "symbols": []}


@pytest.mark.parametrize(
    "changes",
    [
        {"watchlists": [LIST, LIST | {"name": "BANKS"}]},
        {"watchlists": [LIST | {"name": str(number)} for number in range(21)]},
        {"watchlists": [LIST | {"symbols": ["not a stock"]}]},
        {"watchlists": [LIST | {"name": " "}]},
        {"columns": {"screener": ["last"] * 51}},
        {"arrangement": {"sections": {}, "sizes": {"columns": {"left": 101}}}},
        {"password": "hunter2"},
    ],
)
async def test_refuses_what_is_not_a_workspace(client: Client, changes: dict[str, Any]) -> None:
    reply = await client.post(WORKSPACE, json={"workspace": workspace(**changes), "version": 0})
    assert (reply.status_code, reply.json()["error"]["code"]) == (422, "invalid_request")
    assert (await client.get(WORKSPACE)).json()["workspace"] is None


SHARED = f"{LAYOUTS}/shared"
START = f"{LAYOUTS}/start"


async def shared(client: Client) -> list[tuple[str, str | None]]:
    found = (await client.get(SHARED)).json()["layouts"]
    return [(item["layout"]["name"], item["made_by"]) for item in found]


async def test_a_colleague_opens_a_shared_layout_and_keeps_their_own(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client)
        await add_user(owner, "asha", "admin")
        await add_user(owner, "ravi", "trader")
        await add_user(owner, "vera", "viewer")
        asha, ravi = await sign_in(client, "asha"), await sign_in(client, "ravi")
        vera = await sign_in(client, "vera")
        await asha.post(LAYOUTS, json=layout())
        await ravi.post(LAYOUTS, json=layout(panels=["news"]))
        made = await asha.post(SHARED, json={"name": "morning"})
        assert made.status_code == 200, made.text
        # Nothing but the screen and who made it goes to the others.
        assert made.json() == {
            "id": made.json()["id"],
            "made_by": "asha",
            "is_mine": True,
            "is_start": False,
            "shared_at": made.json()["shared_at"],
            "layout": layout(),
        }
        for person in (ravi, vera):
            assert (await person.get(SHARED)).json() == {
                "layouts": [made.json() | {"is_mine": False}]
            }
        assert (await ravi.get(LAYOUTS)).json()["layouts"] == [layout(panels=["news"])]

        # The copy changes when its maker shares again, and not before.
        await asha.post(LAYOUTS, json=layout(panels=["orders"]))
        assert (await ravi.get(SHARED)).json()["layouts"][0]["layout"] == layout()
        again = (await asha.post(SHARED, json={"name": "Morning"})).json()
        assert (again["id"], again["layout"]["panels"]) == (made.json()["id"], ["orders"])
        assert len(await shared(ravi)) == 1

        one = f"{SHARED}/{again['id']}"
        assert (await ravi.delete(one)).status_code == 403
        assert (await vera.post(SHARED, json={"name": "Morning"})).status_code == 403
        assert (await ravi.post(SHARED, json={"name": "Evening"})).status_code == 404
        extra = {"name": "Morning", "note": "ZELQORA"}
        assert (await ravi.post(SHARED, json=extra)).status_code == 422
        assert (await asha.delete(one)).status_code == 204
        assert (await asha.delete(one)).status_code == 404
        assert await shared(ravi) == [] and await names(asha) == ["Morning"]


async def test_a_shared_layout_stays_when_its_maker_leaves(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client)
        await add_user(owner, "asha", "admin")
        await add_user(owner, "ravi", "trader")
        ravi = await sign_in(client, "ravi")
        await ravi.post(LAYOUTS, json=layout())
        await ravi.post(SHARED, json={"name": "Morning"})
        assert (await owner.delete("/api/v1/users/ravi")).status_code == 204
        await add_user(owner, "ravi", "trader")
        asha, new = await sign_in(client, "asha"), await sign_in(client, "ravi")
        left = (await new.get(SHARED)).json()["layouts"][0]
        # Someone else who gets the name doesn't get the layout.
        assert (left["made_by"], left["is_mine"]) == ("ravi", False)
        assert (await new.delete(f"{SHARED}/{left['id']}")).status_code == 403
        assert (await asha.delete(f"{SHARED}/{left['id']}")).status_code == 204
        assert await shared(new) == []


async def test_an_admin_chooses_one_layout_for_new_people(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await sign_in(client)
        await add_user(owner, "asha", "admin")
        await add_user(owner, "ravi", "trader")
        ravi = await sign_in(client, "ravi")
        ids = {}
        for name in ("Evening", "Morning"):
            await ravi.post(LAYOUTS, json=layout(name))
            ids[name] = (await ravi.post(SHARED, json={"name": name})).json()["id"]

        async def starts() -> list[str]:
            found = (await ravi.get(SHARED)).json()["layouts"]
            return [item["layout"]["name"] for item in found if item["is_start"]]

        assert (await ravi.put(START, json={"id": ids["Morning"]})).status_code == 403
        for name in ("Morning", "Evening"):
            assert (await owner.put(START, json={"id": ids[name]})).status_code == 204
            assert await starts() == [name]
        # Neither a wrong id nor sharing it again changes which one it is.
        assert (await owner.put(START, json={"id": "gone"})).status_code == 404
        await ravi.post(SHARED, json={"name": "Evening"})
        assert await starts() == ["Evening"]
        assert (await owner.put(START, json={"id": None})).status_code == 204
        assert await starts() == []


async def test_a_company_shares_a_hundred_layouts_at_most(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("harness_api.preferences.MOST_SHARED", 1)
    for name in ("Morning", "Evening"):
        await client.post(LAYOUTS, json=layout(name))
    replies = [
        (await client.post(SHARED, json={"name": name})).status_code
        for name in ("Morning", "Evening", "Morning")
    ]
    assert replies == [200, 409, 200]
