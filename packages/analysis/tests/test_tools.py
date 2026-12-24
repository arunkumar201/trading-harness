from __future__ import annotations

import pytest
from analysis_support import at
from harness.market import SyntheticProvider
from harness.tools import Health, ToolError, ToolRegistry
from harness.tools.testing import assert_tool_contract
from harness_analysis import (
    AnalysisConnector,
    AnalysisService,
    LiveAnalysisEngine,
    LiveQuote,
    QuoteConnector,
)


@pytest.fixture
def service(provider: SyntheticProvider) -> AnalysisService:
    return AnalysisService(provider, LiveAnalysisEngine(), clock=lambda: at("10:00:00"))


async def test_one_stock(service: AnalysisService) -> None:
    registry = ToolRegistry([AnalysisConnector(service)])
    result = await registry.run("get_live_analysis", {"symbol": "zelqora"})
    assert result.synthetic and result.source == "Sample prices"
    assert "Score" in result.summary and "not a forecast or advice" in result.summary
    assert result.data["analysis"]["instrument"] == "NSE:ZELQORA"
    with pytest.raises(ToolError, match="no stock"):
        await registry.run("get_live_analysis", {"symbol": "RELIANCE"})
    with pytest.raises(ToolError, match="no stock"):
        await registry.run("get_live_analysis", {"symbol": "BSE:RELIANCE"})
    bse = await registry.run("get_live_analysis", {"symbol": "BSE:ZELQORA"})
    assert bse.data["analysis"]["instrument"] == "BSE:ZELQORA"
    # Looked at once, it still doesn't rank beside its own NSE listing.
    service.watch_all()
    rows = (await registry.run("scan_live_analysis", {"limit": 100})).data["rows"]
    assert all(row["instrument"].startswith("NSE:") for row in rows)


async def test_the_newest_candlestick_pattern_is_in_the_words(service: AnalysisService) -> None:
    registry = ToolRegistry([AnalysisConnector(service)])
    views = [service.engine.view(name) for name in service.watch_all()]
    shown = next(v for v in views if v.patterns)
    newest = max(shown.patterns, key=lambda p: p.date)
    summary = (await registry.run("get_live_analysis", {"symbol": shown.instrument})).summary
    assert f"Newest candlestick pattern: {newest.name} ({newest.direction}, " in summary
    assert newest.date in summary
    plain = next(v for v in views if not v.patterns)
    other = await registry.run("get_live_analysis", {"symbol": plain.instrument})
    assert "candlestick" not in other.summary


async def test_quote(service: AnalysisService) -> None:
    registry = ToolRegistry([QuoteConnector(service)])
    result = await registry.run("get_quote", {"symbol": "zelqora"})
    assert result.synthetic and result.source == "Sample prices" and result.as_of
    assert result.summary.startswith(f"ZELQORA is {result.data['price']:.2f}")
    assert "Score" not in result.summary and result.data["symbol"] == "ZELQORA"
    with pytest.raises(ToolError, match=r"RELIANCE.*made-up companies, such as ZELQORA"):
        await registry.run("get_quote", {"symbol": "RELIANCE"})


async def test_scan_ranks_and_counts(service: AnalysisService) -> None:
    registry = ToolRegistry([AnalysisConnector(service)])
    names = service.watch_all()
    assert len(names) == 40
    top = await registry.run("scan_live_analysis", {"limit": 5})
    scores = [row["score"] for row in top.data["rows"]]
    assert len(scores) == 5 and scores == sorted(scores, reverse=True)
    bottom = await registry.run("scan_live_analysis", {"order": "lowest", "limit": 1})
    assert bottom.data["rows"][0]["score"] <= scores[-1]
    breadth = top.data["breadth"]
    assert breadth["advances"] + breadth["declines"] <= 40


async def test_events_and_status(service: AnalysisService) -> None:
    registry = ToolRegistry([AnalysisConnector(service)])
    (status,) = await registry.statuses()
    assert status.health is Health.DEGRADED  # no live price yet
    name = await service.ensure("ZELQORA")
    quiet = await registry.run("get_analysis_events", {})
    assert quiet.data["events"] == []
    price = service.engine.view(name).price
    for seq, (clock, factor) in enumerate(
        [("09:15:00", 1.0), ("09:16:00", 1.0), ("09:17:00", 1.3), ("09:18:00", 1.3)], 1
    ):
        service.ingest(LiveQuote(name, price * factor, at(clock), seq, seq))
    changed = await registry.run("get_analysis_events", {"symbol": "ZELQORA"})
    assert "breakout" in [event["kind"] for event in changed.data["events"]]
    (status,) = await registry.statuses()
    assert status.health is Health.OK and "sample" in status.detail


async def test_every_tool_keeps_the_contract(service: AnalysisService) -> None:
    calls = {
        "get_quote": {"symbol": "ZELQORA"},
        "get_live_analysis": {"symbol": "ZELQORA"},
        "scan_live_analysis": {},
        "get_analysis_events": {},
    }
    tools = {
        tool.name: tool
        for one in (AnalysisConnector(service), QuoteConnector(service))
        for tool in one.tools()
    }
    assert set(calls) == set(tools)
    for name, arguments in calls.items():
        await assert_tool_contract(tools[name], arguments)
