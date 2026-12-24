"""Two copies of the API on one database: people and orders are safe with either of them."""

from __future__ import annotations

import asyncio

from api_support import Connect

PASSWORD = "correct horse battery"  # pragma: allowlist secret
SESSION, ACCOUNT, ORDERS = "/api/v1/session", "/api/v1/paper/account", "/api/v1/paper/orders"
ORIGIN = {"Origin": "http://localhost"}


async def test_a_session_an_order_and_a_stop_hold_in_both_copies(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as one, connect(harness_password=PASSWORD) as two:
        opened = await one.post(SESSION, json={"password": PASSWORD}, headers=ORIGIN)
        assert opened.status_code == 204
        two.cookies = one.cookies
        # The same order sent to both at once, as a browser does that didn't hear the answer.
        order = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2, "client_order_id": "same"}
        placed = await asyncio.gather(
            *(copy.post(ORDERS, json=order, headers=ORIGIN) for copy in (one, two))
        )
        assert [reply.status_code for reply in placed] == [200, 200]
        assert len({reply.json()["id"] for reply in placed}) == 1
        for copy in (one, two):
            assert len((await copy.get(ACCOUNT)).json()["orders"]) == 1
        stop = {"state": "HALTED", "reason": "A look at the books"}
        halted = await one.post("/api/v1/paper/trading-state", json=stop, headers=ORIGIN)
        assert halted.status_code == 200
        assert (await two.get(ACCOUNT)).json()["trading_state"] == "HALTED"
        later = await two.post(ORDERS, json=order | {"client_order_id": "later"}, headers=ORIGIN)
        assert later.json()["status"] == "REJECTED"
        # A sign-out counts at once in the copy that knew the session too.
        assert (await one.delete(SESSION, headers=ORIGIN)).status_code == 204
        assert (await two.get(ACCOUNT)).status_code == 401


async def test_wrong_passwords_are_counted_over_both_copies(connect: Connect) -> None:
    async with connect(harness_password=PASSWORD) as one, connect(harness_password=PASSWORD) as two:
        wrong = {"password": "nope nope nope"}
        for copy in (one, two, one, two, one):
            assert (await copy.post(SESSION, json=wrong, headers=ORIGIN)).status_code == 401
        for copy in (one, two):
            assert (await copy.post(SESSION, json=wrong, headers=ORIGIN)).status_code == 429
