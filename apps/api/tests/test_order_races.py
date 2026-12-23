"""Orders sent at the same moment can't together do what one order may not."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

from api_support import Client


async def _together(client: Client, *orders: dict[str, Any]) -> list[dict[str, Any]]:
    replies = await asyncio.gather(*(client.post("/api/v1/paper/orders", json=o) for o in orders))
    assert {reply.status_code for reply in replies} == {200}
    return [reply.json() for reply in replies]


def _order(side: str, quantity: int, client_id: str) -> dict[str, Any]:
    return {
        "symbol": "ZELQORA",
        "side": side,
        "quantity": quantity,
        "client_order_id": client_id,
    }


async def test_buys_at_once_stay_under_the_limit_for_one_stock(client: Client) -> None:
    bars = (await client.get("/api/v1/market/bars/ZELQORA?days=10")).json()["bars"]
    limits = (await client.get("/api/v1/paper/account")).json()["limits"]
    # One is about 10% of the account, so two fit under 25% and a third doesn't.
    quantity = int(Decimal(100_000) / Decimal(str(bars[-1]["close"])))
    assert limits["max_position_pct"] == 25
    placed = await _together(client, *(_order("BUY", quantity, f"buy-{i}") for i in range(4)))
    assert sorted(o["status"] for o in placed) == ["OPEN", "OPEN", "REJECTED", "REJECTED"]
    assert {o["reason_code"] for o in placed} == {None, "MAX_POSITION"}


async def test_sells_at_once_never_sell_more_than_is_held(client: Client) -> None:
    await _together(client, _order("BUY", 10, "buy"))
    await client.next_session()
    await client.next_session()  # bought shares settle in the session after the fill
    placed = await _together(client, *(_order("SELL", 6, f"sell-{i}") for i in range(4)))
    assert sorted(o["status"] for o in placed) == ["OPEN", "REJECTED", "REJECTED", "REJECTED"]
    account = await client.next_session()
    assert [p["quantity"] for p in account["positions"]] == [4]


async def test_one_id_sent_many_times_at_once_places_one_order(client: Client) -> None:
    placed = await _together(client, *(_order("BUY", 3, "same") for _ in range(10)))
    assert len({o["id"] for o in placed}) == 1
    account = await client.next_session()
    assert [p["quantity"] for p in account["positions"]] == [3]
    assert len(account["orders"]) == 1
