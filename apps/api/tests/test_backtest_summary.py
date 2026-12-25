"""What the chat is told about a finished backtest that a risk limit stopped."""

from typing import Any, cast

from harness.market import SyntheticProvider
from harness.research import BacktestSpec
from harness_api.backtest_runs import BacktestRuns, backtest_tools
from harness_backtest import run_spec


async def test_a_stopped_run_is_summed_up_to_the_stop_and_as_a_whole() -> None:
    source = SyntheticProvider()
    report = run_spec(source, BacktestSpec()).model_dump(mode="json")
    figures = report["figures"]
    stopped_on, whole = figures["stopped_on"], figures["whole_period"]
    assert stopped_on and whole

    class Runs:
        async def get(self, run_id: str) -> dict[str, Any]:
            return {"id": run_id, "state": "done", "report": report}

    tools = {t.name: t for t in backtest_tools(cast("BacktestRuns", Runs()), source)}
    reading = tools["get_backtest"]
    result = await reading.handler(reading.input_model(run_id="a"))  # type: ignore[call-arg] # its own field

    def percent(value: float) -> str:
        return f"{value * 100:.1f}%"

    assert f"to {stopped_on} returned {percent(figures['metrics']['total_return'])}" in (
        result.summary
    )
    assert f"Up to {whole['to']}" in result.summary
    assert percent(whole["metrics"]["total_return"]) in result.summary
    assert result.data["stopped_on"] == stopped_on and result.data["whole_period"] == whole

    report["figures"] = None  # an older run
    assert "A risk limit" not in (await reading.handler(reading.input_model(run_id="a"))).summary  # type: ignore[call-arg] # its own field
