"""Indicators over HTTP. The formulas have their own tests in ``packages/harness``."""

from __future__ import annotations

from typing import Any

import pytest
from api_support import Client, Connect, until

PATH = "/api/v1/market/indicators"
SCAN = "/api/v1/market/indicator-scan"


async def test_the_list_says_how_to_ask_for_each(client: Client) -> None:
    listed = (await client.get(PATH)).json()["indicators"]
    assert {
        *("sma", "ema", "rsi", "macd", "bollinger", "atr", "adx", "stochastic", "vwap"),
        *("supertrend", "obv", "ichimoku", "pivots"),
    } <= {one["id"] for one in listed}
    for one in listed:
        usual = ",".join(f"{s['name']}={s['default']}" for s in one["settings"])
        text = f"{one['id']}:{usual}" if usual else one["id"]
        reply = await client.get(f"{PATH}/ZELQORA", params={"indicator": text, "days": 30})
        assert reply.status_code == 200, reply.text
        (values,) = reply.json()["indicators"]
        assert values["text"] == one["id"]
        assert list(values["lines"]) == [line["name"] for line in one["lines"]]


async def test_values_stand_beside_the_bars_of_the_chart(client: Client) -> None:
    asked = {"indicator": ["rsi", "macd:fast=5"], "days": 90}
    series = (await client.get(f"{PATH}/zelqora", params=asked)).json()
    bars = (await client.get("/api/v1/market/bars/ZELQORA?days=90")).json()["bars"]
    assert (series["symbol"], series["interval"]) == ("ZELQORA", "1d")
    assert series["times"] == [bar["date"] for bar in bars]
    rsi, macd = series["indicators"]
    assert macd["settings"] == {"fast": 5, "slow": 26, "signal": 9, "source": "close"}
    assert {len(line) for line in macd["lines"].values()} == {len(bars)}

    rows = (await client.get("/api/v1/market/screener")).json()["rows"]
    (row,) = [row for row in rows if row["symbol"] == "ZELQORA"]
    assert rsi["lines"]["value"][-1] == pytest.approx(row["rsi_14"], abs=0.01)

    weekly = (await client.get(f"{PATH}/BSE:ZELQORA?indicator=sma&interval=1w")).json()
    assert weekly["symbol"] == "BSE:ZELQORA" and len(weekly["times"]) < 30


async def test_scan_filters_and_pages(client: Client) -> None:
    asked: dict[str, Any] = {"filter": ["rsi < 50", "close > 0"], "column": "macd.signal"}
    data = (await client.get(SCAN, params=asked)).json()
    assert data["columns"] == ["macd.signal", "rsi", "close"]
    assert 0 < data["total"] == len(data["rows"]) < 40
    assert all(row["values"][1] < 50 for row in data["rows"])
    page = (await client.get(SCAN, params={**asked, "limit": 1, "offset": 1})).json()
    assert page["rows"] == data["rows"][1:2] and page["total"] == data["total"]
    every = (await client.get(SCAN, params={"column": "supertrend.trend"})).json()
    assert every["total"] == 40


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        (f"{PATH}/NOSUCH?indicator=rsi", 404, "unknown_symbol"),
        (f"{PATH}/%3Cb%3E?indicator=rsi", 404, "unknown_symbol"),
        (f"{PATH}/ZELQORA", 422, "invalid_request"),
        (f"{PATH}/ZELQORA?" + "&".join(["indicator=rsi"] * 11), 422, "invalid_request"),
        (f"{PATH}/ZELQORA?indicator=" + "a" * 201, 422, "invalid_request"),
        (f"{PATH}/ZELQORA?indicator=moon", 400, "tool_error"),
        (f"{PATH}/ZELQORA?indicator=rsi&interval=2d", 422, "invalid_request"),
        (f"{PATH}/ZELQORA?indicator=rsi&interval=5m", 404, "not_found"),
        (SCAN, 422, "invalid_request"),
        (f"{SCAN}?filter=rsi", 400, "tool_error"),
        (f"{SCAN}?filter=rsi%20%3C%2030&interval=5m", 422, "invalid_request"),
    ],
)
async def test_mistakes(client: Client, path: str, status: int, code: str) -> None:
    reply = await client.get(path)
    assert (reply.status_code, reply.json()["error"]["code"]) == (status, code), reply.text


async def test_intraday_values_come_from_the_live_feed(connect: Connect) -> None:
    async with connect(live_sample_ticks_per_second=2000) as client:
        found: dict[str, Any] = {}

        async def ready() -> bool:
            asked = {"indicator": ["vwap", "pivots"], "interval": "1m"}
            reply = await client.get(f"{PATH}/ZELQORA", params=asked)
            assert reply.status_code == 200, reply.text
            found.update(reply.json())
            return bool(found["times"])

        await until(ready)
        assert found["interval"] == "1m" and found["meta"]["synthetic"] is True
        vwap, pivots = found["indicators"]
        assert len(vwap["lines"]["value"]) == len(found["times"])
        assert vwap["lines"]["value"][-1] > 0 and pivots["lines"]["pivot"][-1] > 0
        assert "T" in found["times"][0]
