import json

import pytest
from harness.market import SyntheticProvider
from harness.testing import FrameProvider, frame
from harness.tools import ToolError, ToolRegistry
from harness.tools.testing import assert_tool_contract
from harness_backtest import replay_tool


class Connector:
    name = title = "replay"

    def __init__(self, provider) -> None:
        self._provider = provider

    def tools(self):
        return [replay_tool(self._provider)]


def registry(provider) -> ToolRegistry:
    return ToolRegistry([Connector(provider)])


async def test_the_replay_keeps_the_tool_contract_and_puts_what_matters_first(
    source: SyntheticProvider,
) -> None:
    result = await assert_tool_contract(
        replay_tool(source), {"lookback": 60, "start": "2025-01-01"}
    )
    assert result.synthetic and result.source == "Synthetic demo prices"
    assert result.as_of == "2025-06-30"
    assert "Momentum replayed" in result.summary and "Orders: " in result.summary
    assert result.data["orders_filled"] > 0
    assert any("made up" in w for w in result.data["warnings"])
    assert list(result.data)[-1] == "equity"
    assert "warnings" in json.dumps(result.data)[:3000]


async def test_the_replay_starts_with_the_money_and_slippage_asked_for() -> None:
    provider = FrameProvider(frame({name: [100.0] * 4 for name in "ABCDE"}))
    asked = {"strategy": "equal_weight", "initial_capital": 50_000, "slippage_bps": 100}
    data = (await registry(provider).run("replay_backtest", asked)).data
    assert data["equity"][0]["value"] == 50_000
    lost = 50_000 - data["metrics"]["final_value"]
    # The limit of 40% in one sector lets two of the five fill, 19.8% each and at 1% above the
    # price: 198 rupees, with charges on top.
    assert data["orders_filled"] == 2
    assert 198 < lost < 240


async def test_orders_that_the_risk_limits_refuse_are_in_the_answer() -> None:
    provider = FrameProvider(frame({"A": [100.0] * 4}))
    asked = {"strategy": "equal_weight", "initial_capital": 50_000}  # 99% in one stock
    result = await registry(provider).run("replay_backtest", asked)
    assert "Orders: 0 filled, 1 refused" in result.summary


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"symbols": ["NOSUCH"]}, "NOSUCH"),
        ({"symbols": []}, "no stocks"),
        ({"start": "2030-01-01"}, "too few sessions"),
        ({"costs": "zero"}, "costs"),  # the charges are always those of the day
        ({"start": "2025-02-01", "end": "2025-01-01"}, "start must be before end"),
    ],
)
async def test_a_replay_that_cannot_run_is_explained(
    source: SyntheticProvider, arguments: dict, message: str
) -> None:
    with pytest.raises(ToolError, match=message):
        await registry(source).run("replay_backtest", arguments)


async def test_a_replay_says_that_early_days_have_no_charge_rates() -> None:
    early = FrameProvider(frame({name: [100.0] * 4 for name in "ABCDE"}, start="2023-03-30"))
    data = (await registry(early).run("replay_backtest", {"strategy": "equal_weight"})).data
    assert data["from"] == "2023-04-03"
    assert any("no charge rates before 2023-04-01" in w for w in data["warnings"])
    before = FrameProvider(frame({"A": [100.0] * 4}, start="2022-01-03"))
    with pytest.raises(ToolError, match="No NSE charge rates for 2022-01-06"):
        await registry(before).run("replay_backtest", {"strategy": "equal_weight"})
