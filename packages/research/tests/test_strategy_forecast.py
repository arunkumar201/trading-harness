"""The strategy and the forecast researcher: past tests and models, never dressed up as proof."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from harness.market import DataMeta, Instrument, SyntheticProvider
from harness.tools import ToolError, ToolRegistry, ToolResult
from harness_research import Reply, ResearchService, SampleNews, SqlRunStore
from harness_research.types import Report, ReportClaim, RunStatus
from research_tools import PROVEN, UNPROVEN, Forecasts, app_tools
from sqlalchemy.ext.asyncio import create_async_engine

SYMBOL = "ZELQORA"
END = date(2026, 12, 18)


class Scripted:
    """Repeats the first line of its first source, as sure as can be, and passes every claim."""

    name = "scripted"

    def __init__(self) -> None:
        self.calls = 0
        self.said: dict[str, list[dict[str, Any]]] = {}

    async def complete(self, system: str, prompt: str) -> Reply:
        self.calls += 1
        rows = [json.loads(line) for line in prompt.splitlines() if line.startswith("{")]
        if "You are the reviewer" in system:
            numbers = [r["claim"] for r in rows if "claim" in r]
            verdicts = [{"claim": n, "verdict": "supported"} for n in numbers]
            return Reply(json.dumps({"verdicts": verdicts}), 100, 20)
        source = rows[0]
        self.said[source["id"].partition("-")[0]] = rows
        claim = {
            "text": source["text"].splitlines()[0],
            "sources": [source["id"]],
            "side": "for",
            "confidence": "high",
        }
        return Reply(json.dumps({"claims": [claim]}), 100, 20)


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[SqlRunStore]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'research.db'}")
    made = SqlRunStore(engine)
    await made.create_tables()
    yield made
    await engine.dispose()


async def report_on(
    store: SqlRunStore, model: Scripted | None = None, registry: ToolRegistry | None = None
) -> tuple[Report, dict[str, ToolResult]]:
    tools = registry or app_tools()
    answers: dict[str, ToolResult] = {}

    async def run_tool(name: str, arguments: dict[str, Any]) -> ToolResult:
        answer = await tools.run(name, arguments)
        assert name not in answers or name in ("get_price_history", "list_instruments")
        answers[name] = answer
        return answer

    news = SampleNews(today=date(2026, 12, 22))
    research = ResearchService(store, run_tool, news, model)
    run, _ = await research.start(SYMBOL)
    assert await research.run_one("worker-1")
    done = await store.get(run.id)
    assert done and done.status is RunStatus.DONE and done.report
    return done.report, answers


def by(report: Report, agent: str) -> list[ReportClaim]:
    return [c for c in report.claims if c.agent == agent]


async def test_with_a_model_the_report_cites_a_backtest_and_a_forecast(store: SqlRunStore) -> None:
    model = Scripted()
    report, _ = await report_on(store, model)
    assert [c.sources for c in by(report, "strategy")] == [["strategy-1"]]
    assert [c.sources for c in by(report, "forecast")] == [["forecast-unproven-5"]]
    assert {"strategy-1", "forecast-unproven-5"} <= {s.id for s in report.sources}
    assert {"strategy.v1", "forecast.v1"} <= set(report.prompts)
    assert report.usage.model_calls == model.calls == 8  # seven researchers and the reviewer
    assert report.usage.input_tokens == 800


async def test_the_backtest_facts_carry_costs_and_limits(store: SqlRunStore) -> None:
    report, answers = await report_on(store)
    run = answers["run_backtest"].data
    assert run["spec"]["symbols"][0] == SYMBOL and run["spec"]["costs"] != "zero"
    first, last = run["equity"][0], run["equity"][-1]
    texts = [c.text for c in by(report, "strategy")]
    result = (last["net"] / run["spec"]["initial_capital"] - 1) * 100
    assert f"returned {result:+.1f}% after costs from {first['date']} to {last['date']}" in texts[0]
    assert SYMBOL in texts[0]
    assert any(f"₹{run['metrics']['total_cost_inr']:,.0f}" in t and "charges" in t for t in texts)
    assert any(t.startswith("The deepest fall of that strategy") for t in texts)
    assert any(t.startswith(f"{SYMBOL} itself changed ") for t in texts)
    assert {c.side for c in by(report, "strategy")} == {"neutral"}  # a rule's result, not the stock
    for warning in run["warnings"]:
        assert f"Backtest: {warning}" in report.warnings
        assert any(warning in text for text in texts)
    assert report.removed == []  # every figure passed the check against its source


async def test_a_stock_with_no_peers_is_bought_and_held(store: SqlRunStore) -> None:
    class NoSectors(SyntheticProvider):
        def instruments(self) -> list[Instrument]:
            return [Instrument(symbol=i.symbol, name="", sector="") for i in super().instruments()]

    report, answers = await report_on(store, registry=app_tools(NoSectors(end=END)))
    spec = answers["run_backtest"].data["spec"]
    assert (spec["strategy"], spec["symbols"]) == ("equal_weight", [SYMBOL])
    assert by(report, "strategy")[0].text.startswith(f"Buying {SYMBOL} and keeping it returned ")


async def test_unadjusted_prices_are_not_backtested(store: SqlRunStore) -> None:
    class Unadjusted(SyntheticProvider):
        def meta(self) -> DataMeta:
            return super().meta().model_copy(update={"adjusted": False})

    report, answers = await report_on(store, registry=app_tools(Unadjusted(end=END)))
    assert "run_backtest" not in answers and not by(report, "strategy")
    assert any("no strategy was tested" in w for w in report.warnings)


async def test_a_refused_backtest_leaves_the_rest_of_the_report(store: SqlRunStore) -> None:
    tools = app_tools()
    run = tools.run

    async def refuses(name: str, arguments: dict[str, Any]) -> ToolResult:
        if name == "run_backtest":
            raise ToolError("Your plan has no backtests left this month.")
        return await run(name, arguments)

    tools.run = refuses  # type: ignore[method-assign]
    report, _ = await report_on(store, registry=tools)
    assert "Missing from this report: strategy." in report.points_to_weigh
    assert any("no backtests left" in w for w in report.warnings)
    assert by(report, "price") and by(report, "forecast")


async def test_an_unproven_model_is_called_unproven_whatever_the_ai_says(
    store: SqlRunStore,
) -> None:
    report, _ = await report_on(store, Scripted())
    (claim,) = by(report, "forecast")  # the AI was sure, and the reviewer agreed
    assert claim.opinion and claim.confidence == "low" and claim.side == "neutral"
    assert claim.note and "not proven" in claim.note
    assert any("m1" in w and "not proven" in w for w in report.warnings)


async def test_without_a_key_the_forecast_shows_its_costs_and_record(store: SqlRunStore) -> None:
    report, _ = await report_on(store)
    said = [c.text for c in by(report, "forecast")]
    assert said == [
        "Model m1, which is not proven, expects ZELQORA to move +1.24% over the 5 sessions after "
        "2026-12-18, or +0.94% after costs of 0.30%. It leans towards a gain before costs.",
        f"Model m1: {UNPROVEN['track_record']}",
    ]
    assert {c.side for c in by(report, "forecast")} == {"neutral"}
    assert report.removed == []
    # Without its timestamps, whose seconds can read 57.3 by chance.
    whole = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+(Z|[+-]\d\d:\d\d)?", "", report.model_dump_json())
    assert "57.3" not in whole  # a report gives no odds


async def test_a_proven_model_is_not_called_unproven(store: SqlRunStore) -> None:
    late = PROVEN | {"horizon": 20, "late": True}
    report, _ = await report_on(store, registry=app_tools(forecasts=Forecasts(PROVEN, late)))
    claims = by(report, "forecast")
    assert {i for c in claims for i in c.sources} == {"forecast-5", "forecast-unproven-20"}
    fine = [c for c in claims if c.sources == ["forecast-5"]]
    assert not any(c.opinion or "not proven" in c.text for c in fine)
    assert "160 of its 300" in fine[1].text
    assert any("made late" in c.text for c in claims)


async def test_no_forecast_is_a_gap_that_the_report_names(store: SqlRunStore) -> None:
    report, _ = await report_on(store, registry=app_tools(forecasts=Forecasts()))
    assert not by(report, "forecast")
    assert any("No forecast model is in use yet." in gap for gap in report.unknown)
    assert "Missing from this report: forecast." not in report.points_to_weigh

    refused = {"model_id": "m1", "horizon": 5, "as_of": "2026-12-18", "reason": "too few prices"}
    tools = app_tools(forecasts=Forecasts(without=[refused]))
    report, _ = await report_on(store, registry=tools)
    assert any("m1" in gap and "too few prices" in gap for gap in report.unknown)

    held = Forecasts(held_back=[{"horizon": 5, "model_stage": "shadow"}])
    report, _ = await report_on(store, registry=app_tools(forecasts=held))
    assert not by(report, "forecast")
    assert any("not proven, so its figures are left out" in gap for gap in report.unknown)
