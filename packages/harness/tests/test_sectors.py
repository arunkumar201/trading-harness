"""Which sector people mean, and the stocks that are in it."""

from __future__ import annotations

import pytest
from harness.connectors import MarketConnector
from harness.market import SyntheticProvider
from harness.sectors import asked_sector, sector_key
from harness.tools import ToolRegistry


@pytest.mark.parametrize("name", ["Banks", "bank", " Banking "])
def test_one_name_for_a_sector(name: str) -> None:
    assert sector_key(name) == "banks"


@pytest.mark.parametrize(
    ("text", "sector"),
    [
        ("Show me it stocks", "it"),
        ("stocks in the auto sector", "auto"),
        ("steel companies", "metals"),
        ("how is it", None),
        ("it", None),
        ("a bank called me", None),
    ],
)
def test_the_sector_of_a_question(text: str, sector: str | None) -> None:
    assert asked_sector(text) == sector


async def test_a_sector_comes_with_closes_and_moves(demo: SyntheticProvider) -> None:
    tools = ToolRegistry([MarketConnector(demo)])
    rows = (await tools.run("list_instruments", {"sector": "banking"})).data["instruments"]
    assert {row["sector"] for row in rows} == {"Banks"}
    assert all(row["close"] > 0 for row in rows)


async def test_an_unknown_sector_names_the_ones_there_are(demo: SyntheticProvider) -> None:
    found = await ToolRegistry([MarketConnector(demo)]).run("list_instruments", {"sector": "toys"})
    assert found.data["instruments"] == []
    assert "Banks" in found.summary
