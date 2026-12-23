from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from pathlib import Path

import pytest
from harness.connectors import MarketConnector, PaperConnector, ResearchConnector
from harness.market import BhavcopyProvider, SyntheticProvider
from harness.paper import OrderRefused, OrderTicket, PaperAccount
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import Effect, Health, ToolError, ToolRegistry

TICKET = OrderTicket(symbol="ZELQORA", side="BUY", quantity=1)


def _account(provider: SyntheticProvider) -> PaperAccount:
    return PaperAccount(provider, clock=SessionClock(provider))


@pytest.fixture
def registry(demo: SyntheticProvider) -> ToolRegistry:
    return ToolRegistry(
        [MarketConnector(demo), ResearchConnector(demo), PaperConnector(_account(demo))]
    )


def test_names_effects_and_schemas(registry: ToolRegistry) -> None:
    effects = {t.name: t.effect for t in registry.tools()}
    assert effects == {
        "list_instruments": Effect.READ,
        "get_price_history": Effect.READ,
        "get_market_overview": Effect.READ,
        "get_market_regime": Effect.READ,
        "run_backtest": Effect.READ,
        "get_factor_ic": Effect.READ,
        "get_paper_account": Effect.READ,
        "draft_paper_order": Effect.SIMULATE,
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
        ("get_market_regime", {}, {"state", "trend_pct", "volatility_pct", "sessions", "meta"}),
        ("run_backtest", {}, {"run_id", "spec", "metrics", "equity", "folds", "warnings"}),
        ("get_factor_ic", {"factor": "roc20"}, {"ic_mean", "t_stat_non_overlapping"}),
        ("get_paper_account", {}, {"cash", "equity", "positions", "orders", "limits"}),
        (
            "draft_paper_order",
            {"symbol": "ZELQORA", "side": "BUY", "quantity": 1},
            {"draft"},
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


async def test_draft_places_nothing(demo: SyntheticProvider) -> None:
    connector = PaperConnector(_account(demo))
    before = connector.account.to_state()
    result = await ToolRegistry([connector]).run(
        "draft_paper_order", {"symbol": "zelqora", "side": "BUY", "quantity": 2}
    )
    draft = result.data["draft"]
    assert draft.keys() == {"ticket", "estimated_value", "estimated_charges"}
    assert OrderTicket.model_validate(draft["ticket"]).quantity == 2
    assert Decimal(draft["estimated_value"]) > Decimal(draft["estimated_charges"]) > 0
    assert connector.account.to_state() == before
    assert connector.account.pending_events == ()


async def test_mistakes_and_refusals_are_errors(registry: ToolRegistry) -> None:
    with pytest.raises(OrderRefused, match="don't hold") as refused:
        await registry.run(
            "draft_paper_order", {"symbol": "ZELQORA", "side": "SELL", "quantity": 1}
        )
    assert refused.value.code == "NO_POSITION"
    for tool, arguments in [
        ("get_price_history", {"symbol": "RELIANCE"}),
        ("cancel_paper_order", {"order_id": "nope"}),
        ("draft_paper_order", {"symbol": "ZELQORA", "side": "HOLD", "quantity": 1}),
        ("place_paper_order", {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}),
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

    connector = PaperConnector(_account(demo), on_change=fail)
    before = connector.account.to_state()
    with pytest.raises(OSError, match="disk full"):
        await connector.change(lambda account: account.place_order(TICKET))
    assert connector.account.to_state() == before
    assert connector.account.pending_events == ()


async def test_many_orders_at_once_stay_consistent() -> None:
    events = []

    async def save(account: PaperAccount) -> None:
        events.extend(account.drain_events())
        await asyncio.sleep(0)

    provider = FrameProvider(frame({TICKET.symbol: [100.0, 100.0]}), 1)
    connector = PaperConnector(_account(provider), on_change=save)
    await asyncio.gather(
        *(connector.change(lambda account: account.place_order(TICKET)) for _ in range(50))
    )
    provider.advance()
    snapshot = await connector.change(lambda account: account.snapshot())
    assert snapshot.positions[0].quantity == 50
    assert len({o.id for o in snapshot.orders}) == 50
    assert [e.sequence for e in events] == list(range(1, 102))  # 50 taken, one session, 50 filled


async def test_status(tmp_path: Path) -> None:
    empty = MarketConnector(BhavcopyProvider(tmp_path))
    assert (await empty.status())[0] is Health.NOT_CONFIGURED
    live = SyntheticProvider()
    assert (await MarketConnector(live).status())[0] is Health.OK
    paper = PaperConnector(PaperAccount(live))
    assert (await paper.status())[0] is Health.OK
    paper.account.set_kill_switch(True, "testing")
    assert await paper.status() == (Health.DEGRADED, "Trading is stopped: testing")
