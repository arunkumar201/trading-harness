"""The real-time analysis as the app serves it."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from api_support import Client, Connect, read_events
from harness_api.analysis_stream import as_json, events

SYMBOL = "ZELQORA"


async def first_live(client: Client) -> None:
    stream = client.services.analysis.updates([f"NSE:{SYMBOL}"])
    async with asyncio.timeout(20):
        async for update in stream:
            if any(view.status == "live" for view in update.analyses):
                break
    await stream.aclose()


async def test_sample_feed_drives_the_analysis(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=2000) as client:
        await first_live(client)
        stream = events(client.services.analysis.updates([f"NSE:{SYMBOL}"]))
        async with asyncio.timeout(10):
            first, second = await anext(stream), await anext(stream)
        await stream.aclose()
        for frame in (first, second):
            head, body = frame.decode().strip().split("\n")
            assert head == "event: update"
            (view,) = json.loads(body.removeprefix("data: "))["analyses"]
            assert view["instrument"] == f"NSE:{SYMBOL}" and view["synthetic"]
        assert view["status"] == "live"


async def test_shared_text_is_the_same_as_that_of_the_update(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=2000) as client:
        await first_live(client)
        stream = client.services.analysis.updates()
        async with asyncio.timeout(10):
            update = await anext(stream)
        await stream.aclose()
        assert update.analyses
        assert await as_json(update) == update.model_dump_json()


async def test_chat_commands(client: Client) -> None:
    reply = await client.post("/api/v1/chat", json={"message": f"/analyze {SYMBOL.lower()}"})
    ended = [data for kind, data in read_events(reply.text) if kind == "tool_end"]
    assert ended[0]["name"] == "get_live_analysis" and ended[0]["ok"]
    assert "not a forecast or advice" in ended[0]["result"]["summary"]
    reply = await client.post("/api/v1/chat", json={"message": "/scan"})
    assert "watched stocks" in reply.text


async def test_quiet_stream_sends_a_keep_alive(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=0) as client:
        await client.services.analysis.ensure(SYMBOL)
        stream = events(client.services.analysis.updates([f"NSE:{SYMBOL}"]), keep_alive=0.01)
        async with asyncio.timeout(5):
            assert (await anext(stream)).startswith(b"event: update")
            assert await anext(stream) == b": still working\n\n"
        await stream.aclose()


async def test_unknown_symbol_is_refused(client: Client) -> None:
    reply = await client.get("/api/v1/analysis/stream", params={"symbols": "RELIANCE"})
    assert reply.status_code == 404


# --- the scan and the switch ----------------------------------------------------------------------

SCAN = "/api/v1/analysis/scan"


async def scan_all(client: Client) -> dict[str, Any]:
    """Without a feed, the first look loads the history in the background."""
    async with asyncio.timeout(60):
        while True:
            reply = await client.get(SCAN, params={"limit": 200})
            assert reply.status_code == 200, reply.text
            found: dict[str, Any] = reply.json()
            if found["read"] and not found["loading"]:
                return found
            await asyncio.sleep(0.2)


async def test_the_scan_filters_sorts_and_pages_every_stock(connect: Connect) -> None:
    async with connect() as client:
        everything = await scan_all(client)
        rows = everything["rows"]
        assert everything["read"] == everything["stocks"] == everything["total"] >= len(rows) > 5
        assert everything["score_tested"] is False and everything["score_version"]
        assert everything["synthetic"] is True and everything["live"] is False
        assert [r["score"] for r in rows] == sorted((r["score"] for r in rows), reverse=True)

        pages = [
            (await client.get(SCAN, params={"limit": 3, "offset": offset})).json()["rows"]
            for offset in (0, 3)
        ]
        assert [*pages[0], *pages[1]] == rows[:6]

        sector, trend = rows[0]["sector"], rows[0]["trend"]
        wanted = {"sector": sector, "trend": trend, "sort": "symbol", "descending": "false"}
        fits = (await client.get(SCAN, params=wanted)).json()
        assert {(r["sector"], r["trend"]) for r in fits["rows"]} == {(sector, trend)}
        names = [r["instrument"] for r in fits["rows"]]
        assert names == sorted(names)

        one = (await client.get(SCAN, params={"text": SYMBOL.lower()})).json()
        assert [r["instrument"] for r in one["rows"]] == [f"NSE:{SYMBOL}"]
        assert (await client.get(SCAN, params={"sort": "advice"})).status_code == 422


async def test_off_stops_the_analysis_and_leaves_the_price(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=2000) as client:
        await first_live(client)
        stream = events(client.services.analysis.updates([f"NSE:{SYMBOL}"]))
        await anext(stream)
        body = {"revision": 0, "enabled": False}
        reply = await client.patch("/api/v1/integrations/live_analysis", json=body)
        assert reply.status_code == 200 and reply.json()["state"] == "off", reply.text

        async with asyncio.timeout(5):  # an open stream ends, and without an error
            async for _ in stream:
                pass
        for path in (SCAN, "/api/v1/analysis/stream"):
            refused = await client.get(path)
            assert refused.status_code == 409
            assert refused.json()["error"]["code"] == "integration_off"
        assert not client.services.analysis.engine.watching
        tools = {tool["name"] for tool in (await client.get("/api/v1/tools")).json()["tools"]}
        assert "get_quote" in tools and "get_live_analysis" not in tools
        price = await client.post("/api/v1/tools/get_quote", json={"arguments": {"symbol": SYMBOL}})
        assert price.status_code == 200

        body = {"revision": 1, "enabled": True, "settings": {"surge_ratio": 3}}
        reply = await client.patch("/api/v1/integrations/live_analysis", json=body)
        assert reply.json()["enabled"] is True
        engine = client.services.analysis.engine
        assert engine.watching and engine.surge_ratio == 3
        assert (await client.get(SCAN)).status_code == 200


async def test_no_summary_sounds_like_advice(client: Client) -> None:
    for name, arguments in (("get_live_analysis", {"symbol": SYMBOL}), ("scan_live_analysis", {})):
        reply = await client.post(f"/api/v1/tools/{name}", json={"arguments": arguments})
        words = reply.json()["summary"].lower()
        assert " buy" not in words and " sell" not in words
