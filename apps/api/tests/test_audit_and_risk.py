"""The two reads behind the Risk and Audit panels."""

from __future__ import annotations

from datetime import datetime, timedelta

from api_support import Client, Connect, client_for, database_down
from harness.calendar import IST
from harness_api.audit import verify

ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2}
ORDERS = "/api/v1/paper/orders"
AUDIT = "/api/v1/audit"


async def test_risk_shows_each_limit_and_its_use(client: Client) -> None:
    await client.post(ORDERS, json=ORDER)
    view = (await client.get("/api/v1/paper/risk")).json()
    limits = {use["name"]: use for use in view["limits"]}
    assert view["limits_version"] == 1 and view["synthetic"] is True
    assert limits["max_open_positions"] == {
        "name": "max_open_positions",
        "unit": "count",
        "limit": "10",
        "used": "1",
        "used_pct": 10.0,
        "subject": None,
    }
    assert limits["max_position_pct"]["subject"] == "ZELQORA"
    assert limits["max_daily_loss"]["limit"] == "30000.00"
    assert limits["max_order_value"]["used"] is None
    account = (await client.get("/api/v1/paper/account")).json()
    assert view["as_of"] == account["as_of"]


async def test_the_audit_log_is_read_in_pages(client: Client) -> None:
    empty = (await client.get(AUDIT)).json()
    assert empty == {"entries": [], "next": None}
    for i in range(4):
        await client.post(ORDERS, json=ORDER, headers={"X-Request-ID": f"trace-{i:04}"})
    stop = {"state": "HALTED", "reason": "Lunch"}
    await client.post("/api/v1/paper/trading-state", json=stop)

    first = (await client.get(AUDIT, params={"limit": 3})).json()
    assert [e["seq"] for e in first["entries"]] == [5, 4, 3]
    assert first["entries"][0] | {"at": "", "trace_id": ""} == {
        "seq": 5,
        "at": "",
        "actor": "local",
        "action": "trading.halted",
        "reason": "Lunch",
        "limits_version": 1,
        "trace_id": "",
        "orders": [],
        "user": None,
        "user_change": None,
        "integration": None,
    }
    (order,) = first["entries"][1]["orders"]
    assert order.pop("id")
    assert order == ORDER
    assert first["entries"][1]["trace_id"] == "trace-0003"
    rest = (await client.get(AUDIT, params={"limit": 3, "before": first["next"]})).json()
    assert [e["seq"] for e in rest["entries"]] == [2, 1]
    assert rest["next"] is None
    # A page that ends exactly at the first row has nothing after it.
    assert (await client.get(AUDIT, params={"limit": 5})).json()["next"] is None
    assert (await verify(client.services.sessions)).ok  # reading writes nothing
    assert (await client.get(AUDIT, params={"limit": 500})).status_code == 422
    # Past what the database can count, which was a 500.
    assert (await client.get(AUDIT, params={"before": 2**63})).status_code == 422
    assert (await client.get(AUDIT, params={"before": 2**63 - 1})).status_code == 200


async def test_both_need_a_login_and_a_database(connect: Connect) -> None:
    async with connect(harness_password="correct horse battery") as client:
        for path in (AUDIT, "/api/v1/paper/risk"):
            assert (await client.get(path)).status_code == 401
    async with connect() as client:
        with database_down(client.services):
            for path in (AUDIT, "/api/v1/paper/risk"):
                assert (await client.get(path)).status_code == 503


PASSWORD = "correct horse battery"
OWN = {"Origin": "http://localhost"}


async def _sign_in(client: Client, name: str | None = None) -> Client:
    computer = client_for(client)
    computer.headers.update(OWN)
    body = {"password": PASSWORD} | ({"name": name} if name else {})
    assert (await computer.post("/api/v1/session", json=body)).status_code == 204
    return computer


async def _found(client: Client, **search: str) -> list[tuple[str, str | None]]:
    reply = await client.get(AUDIT, params=search)
    assert reply.status_code == 200, reply.text
    return [(entry["action"], entry["user"]) for entry in reply.json()["entries"]]


async def test_a_change_of_a_user_says_who_and_what(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as client:
        owner = await _sign_in(client)
        for name, role in (("asha", "admin"), ("ravi", "viewer")):
            person = {"name": name, "role": role, "password": PASSWORD, "temporary": False}
            assert (await owner.post("/api/v1/users", json=person)).status_code == 201
        change = {"role": "trader", "disabled": False}
        assert (await owner.patch("/api/v1/users/ravi", json=change)).status_code == 200
        ravi = await _sign_in(client, "ravi")

        changed = {"role_before": "viewer", "role_after": "trader", "done": []}
        for reader, seen in ((owner, changed), (ravi, None)):
            entries = (await reader.get(AUDIT)).json()["entries"]
            (entry,) = [entry for entry in entries if entry["action"] == "user.change"]
            assert (entry["user"], entry["user_change"]) == ("ravi", seen)

        about_ravi = [("session.login", "ravi"), ("user.change", "ravi"), ("user.add", "ravi")]
        assert await _found(owner, person="Rav") == about_ravi
        assert await _found(owner, person="owner") == [
            *(("user.change", "ravi"), ("user.add", "ravi"), ("user.add", "asha")),
            ("session.login", None),
        ]
        # Signs that a database reads as "anything", and a quote that would reach the next field.
        for nobody in ("%", "_", 'ravi","client', "\\"):
            assert await _found(owner, person=nobody) == []


async def test_the_audit_log_is_searched_by_days_in_india(client: Client) -> None:
    await client.post(ORDERS, json=ORDER)
    (entry,) = (await client.get(AUDIT)).json()["entries"]
    today = datetime.fromisoformat(entry["at"]).astimezone(IST).date()
    day = timedelta(days=1)
    assert len(await _found(client, since=str(today), until=str(today))) == 1
    assert await _found(client, since=str(today + day)) == []
    assert await _found(client, until=str(today - day)) == []
    for wrong in ("0001-01-01", "9999-12-31", "today"):
        assert (await client.get(AUDIT, params={"since": wrong})).status_code == 422


async def test_the_audit_log_is_read_by_kind(client: Client) -> None:
    for state in ("HALTED", "ACTIVE"):
        change = {"state": state, "reason": "Lunch"}
        assert (await client.post("/api/v1/paper/trading-state", json=change)).status_code == 200
    await client.post(ORDERS, json=ORDER)
    every = await _found(client)
    found = {
        kind: await _found(client, kind=kind) for kind in ("orders", "safety", "people", "system")
    }
    assert found["orders"] == [("order.place", None)]
    assert {action for action, _ in found["safety"]} == {"trading.halted", "trading.active"}
    assert found["people"] == []
    # Each entry is of one kind, so none is lost and none shows twice.
    assert sorted(entry for entries in found.values() for entry in entries) == sorted(every)
    assert (await client.get(AUDIT, params={"kind": "other"})).status_code == 422
