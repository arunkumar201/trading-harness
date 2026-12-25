"""The screener in the chat gives what the screener on the screen gives for the same filters."""

from __future__ import annotations

from typing import Any

import pytest
from api_support import PROVIDER, Client, Connect, ScriptedModel, Step
from harness.screener import ScreenerRow, ScreenFilters, screen
from harness.testing import FrameProvider, frame
from harness.tools import ToolError
from harness.tools.testing import assert_tool_contract
from harness_api.chat.screen_tool import ScreenConnector

ASKED: dict[str, Any] = {"sector": "bank", "presets": ["above_sma", "high_volume"]}


async def test_the_chat_shows_the_filters_and_the_stocks_of_the_screen(connect: Connect) -> None:
    model = ScriptedModel(steps=[Step("", ("screen_stocks", ASKED)), Step("Here, in this demo.")])
    async with connect(model=model) as client:
        page = (await client.get("/api/v1/market/screener")).json()
        events = await client.ask("bank stocks above their average with rising volume")
    (ended,) = [data for kind, data in events if kind == "tool_end"]
    assert ended["ok"], ended
    data = ended["result"]["data"]
    # As the prices write the sector, so that the list on the screen has it.
    filters = {"text": "", "sector": "Banks", "presets": ["above_sma", "high_volume"]}
    assert data["filters"] == filters
    assert data["sort"] == {"key": "vs_sma_50", "descending": True}

    rows = [ScreenerRow.model_validate(row) for row in page["rows"]]
    expected, _ = screen(rows, ScreenFilters.model_validate(filters))
    assert data["rows"] == [row.model_dump(mode="json") for row in expected[:10]]
    assert (data["matches"], data["total"]) == (len(expected), 40)
    assert (data["flows"], data["meta"]) == (page["flows"], page["meta"])


async def test_every_filter_works_and_says_what_it_did(client: Client) -> None:
    body = {"arguments": {"presets": ["near_high"]}}
    found = (await client.post("/api/v1/tools/screen_stocks", json=body)).json()
    assert found["synthetic"] is True
    assert found["data"]["matches"] >= len(found["data"]["rows"]) > 0
    assert found["summary"].endswith("Filters: Near 52w high.")


@pytest.mark.parametrize(
    ("arguments", "why"),
    [
        ({}, "at least one filter"),
        ({"text": "  "}, "at least one filter"),
        ({"sector": "Moon"}, "No sector here is called Moon. Choose of Auto, Banks"),
        ({"presets": ["gainers", "losers"]}, "no stock can match both"),
        ({"presets": ["cheap"]}, "can't use"),
        ({"pe_ratio": 20}, "can't use"),
    ],
)
async def test_a_filter_that_the_screen_does_not_have_is_refused(
    client: Client, arguments: dict[str, Any], why: str
) -> None:
    reply = await client.post("/api/v1/tools/screen_stocks", json={"arguments": arguments})
    assert reply.status_code == 400
    assert why in reply.json()["error"]["message"]


async def test_real_prices_say_that_no_delivery_share_is_loaded() -> None:
    (tool,) = ScreenConnector(FrameProvider(frame({"A": [100.0] * 30}))).tools()
    result = await assert_tool_contract(tool, {"presets": ["high_delivery"]})
    assert result.summary.startswith("0 of 1 stocks match")
    assert "No delivery share is loaded" in result.summary
    assert result.data["flows"] is None
    assert not result.synthetic


async def test_prices_without_sectors() -> None:
    class NoSectors(FrameProvider):
        def instruments(self) -> list[Any]:
            return [i.model_copy(update={"sector": ""}) for i in super().instruments()]

    (tool,) = ScreenConnector(NoSectors(frame({"A": [100.0] * 30}))).tools()
    with pytest.raises(ToolError, match="don't say which sector"):
        await tool.handler(ScreenFilters(sector="IT"))


async def test_the_tool_keeps_its_contract() -> None:
    (tool,) = ScreenConnector(PROVIDER).tools()
    assert (await assert_tool_contract(tool, ASKED)).synthetic
