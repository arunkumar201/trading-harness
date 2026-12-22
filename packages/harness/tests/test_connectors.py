from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from harness.connectors import MarketConnector, PaperConnector, ResearchConnector
from harness.market import BhavcopyProvider, SyntheticProvider
from harness.paper import PaperAccount
from harness.tools import Effect, Health, ToolError, ToolRegistry


@pytest.fixture
def registry(demo: SyntheticProvider) -> ToolRegistry:
    return ToolRegistry(
        [MarketConnector(demo), ResearchConnector(demo), PaperConnector(PaperAccount(demo))]
    )


def test_names_effects_and_schemas(registry: ToolRegistry) -> None:
    effects = {t.name: t.effect for t in registry.tools()}
    assert effects == {
        "list_instruments": Effect.READ,
        "get_price_history": Effect.READ,
        "get_market_overview": Effect.READ,
        "run_backtest": Effect.READ,
        "get_factor_ic": Effect.READ,
        "get_paper_account": Effect.READ,
        "place_paper_order": Effect.SIMULATE,
        "cancel_paper_order": Effect.SIMULATE,
    }
    for tool in registry.tools():
        for name, schema in tool.input_model.model_json_schema().get("properties", {}).items():
            assert schema.get("description"), f"{tool.name}.{name} has no description"


@pytest.mark.parametrize(
    ("tool", "arguments", "keys"),
    [
        ("list_instruments", {"sector": "it"}, {"instruments", "meta"}),
        ("get_price_history", {"symbol": "zelqora", "days": 30}, {"symbol", "bars", "meta"}),
        ("get_market_overview", {}, {"meta", "breadth", "sectors", "movers", "index"}),
        ("run_backtest", {}, {"run_id", "spec", "metrics", "equity", "folds", "warnings"}),
        ("get_factor_ic", {"factor": "roc20"}, {"ic_mean", "t_stat_non_overlapping"}),
        ("get_paper_account", {}, {"cash", "equity", "positions", "orders", "limits"}),
        (
            "place_paper_order",
            {"symbol": "ZELQORA", "side": "BUY", "quantity": 1},
            {"order"},
        ),
    ],
)
async def test_every_tool_returns_labelled_json(
    registry: ToolRegistry, tool: str, arguments: dict[str, object], keys: set[str]
) -> None:
    result = await registry.run(tool, arguments)
    json.dumps(result.model_dump(mode="json"), allow_nan=False)
    assert keys <= result.data.keys()
    assert result.synthetic
    assert result.as_of == "2026-12-21"
    assert result.summary


async def test_refusal_is_a_result_and_mistakes_are_errors(registry: ToolRegistry) -> None:
    result = await registry.run(
        "place_paper_order", {"symbol": "ZELQORA", "side": "SELL", "quantity": 1}
    )
    assert result.data["order"]["status"] == "REJECTED"
    assert "refused" in result.summary
    for tool, arguments in [
        ("get_price_history", {"symbol": "RELIANCE"}),
        ("cancel_paper_order", {"order_id": "nope"}),
        ("place_paper_order", {"symbol": "ZELQORA", "side": "HOLD", "quantity": 1}),
        ("get_factor_ic", {"factor": "nope"}),
    ]:
        with pytest.raises(ToolError):
            await registry.run(tool, arguments)


async def test_on_run_gets_the_report(demo: SyntheticProvider) -> None:
    seen = []

    async def save(report: object) -> str:
        seen.append(report)
        return "run-1"

    result = await ToolRegistry([ResearchConnector(demo, on_run=save)]).run("run_backtest", {})
    assert result.data["run_id"] == "run-1"
    assert len(seen) == 1


async def test_failed_save_undoes_the_order(demo: SyntheticProvider) -> None:
    async def fail(account: PaperAccount) -> None:
        raise OSError("disk full")

    connector = PaperConnector(PaperAccount(demo), on_change=fail)
    before = connector.account.to_state()
    with pytest.raises(OSError, match="disk full"):
        await ToolRegistry([connector]).run(
            "place_paper_order", {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}
        )
    assert connector.account.to_state() == before


async def test_many_orders_at_once_stay_consistent(demo: SyntheticProvider) -> None:
    async def save(account: PaperAccount) -> None:
        await asyncio.sleep(0)

    connector = PaperConnector(PaperAccount(demo), on_change=save)
    registry = ToolRegistry([connector])
    ticket = {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}
    await asyncio.gather(*(registry.run("place_paper_order", ticket) for _ in range(50)))
    snapshot = connector.account.snapshot()
    assert snapshot.positions[0].quantity == 50
    assert len({o.id for o in snapshot.orders}) == 50


async def test_status(tmp_path: Path) -> None:
    empty = MarketConnector(BhavcopyProvider(tmp_path))
    assert (await empty.status())[0] is Health.NOT_CONFIGURED
    live = SyntheticProvider()
    assert (await MarketConnector(live).status())[0] is Health.OK
    paper = PaperConnector(PaperAccount(live))
    assert (await paper.status())[0] is Health.OK
    paper.account.set_kill_switch(True, "testing")
    assert await paper.status() == (Health.DEGRADED, "Trading is stopped: testing")
