"""The real-time analysis as the app serves it."""

from __future__ import annotations

import asyncio
import json

from api_support import Client, Connect, read_events
from harness_api.analysis_stream import events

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
