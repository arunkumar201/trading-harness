"""The registry's refusals and time limits, and the contract kit on good and bad tools."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from harness.connectors import MarketConnector, PaperConnector, ResearchConnector
from harness.market import SyntheticProvider
from harness.paper import OrderTicket, PaperAccount
from harness.testing import SessionClock
from harness.tools import (
    Effect,
    Health,
    Tool,
    ToolError,
    ToolForbidden,
    ToolInput,
    ToolInputError,
    ToolRegistry,
    ToolResult,
    ToolTimeout,
    ToolUnavailable,
)
from harness.tools.testing import assert_tool_contract
from pydantic import ConfigDict


class Word(ToolInput):
    word: str = "hello"


GOOD = ToolResult(summary="Said it.", source="test", as_of="2026-12-23")


async def _good(_: Word) -> ToolResult:
    return GOOD


async def _hang(_: Word) -> ToolResult:
    await asyncio.sleep(30)
    raise AssertionError


async def _break(_: Word) -> ToolResult:
    raise RuntimeError("boom")


async def _refuse(_: Word) -> ToolResult:
    raise ToolError("Not today.")


def _returns(value: Any) -> Callable[[Word], Awaitable[Any]]:
    async def handle(_: Word) -> Any:
        return value

    return handle


def make(handler: Callable[[Any], Awaitable[Any]] = _good, **changes: Any) -> Tool:
    return Tool(
        **{"name": "say", "description": "Says a word.", "input_model": Word} | changes,
        handler=handler,
    )


class Holder:
    name = title = "holder"

    def __init__(self, *tools: Tool) -> None:
        self._tools = tools

    def tools(self) -> tuple[Tool, ...]:
        return self._tools

    async def status(self) -> tuple[Health, str]:
        return Health.OK, ""


async def test_an_admin_tool_is_refused_and_the_try_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ran = []

    async def handle(_: Word) -> ToolResult:
        ran.append(1)
        return GOOD

    admin = make(handle, name="raise_limit", effect=Effect.ADMIN)
    registry = ToolRegistry([Holder(admin, make())])
    assert [tool.name for tool in registry.tools()] == ["say"]
    with pytest.raises(ToolForbidden, match="Only a person"):
        registry.get("raise_limit")
    caplog.clear()
    with pytest.raises(ToolForbidden):
        await registry.run("raise_limit", {})
    assert ran == []
    (line,) = caplog.records
    assert (line.levelno, line.message, line.__dict__["tool"]) == (
        logging.WARNING,
        "tool_forbidden",
        "raise_limit",
    )


async def test_a_hanging_tool_is_stopped_at_its_own_limit() -> None:
    stopped = asyncio.Event()

    async def hang(_: Word) -> ToolResult:
        try:
            await asyncio.sleep(30)
        finally:
            stopped.set()
        raise AssertionError

    registry = ToolRegistry([Holder(make(hang, timeout_s=0.05))])
    async with asyncio.timeout(5):
        with pytest.raises(ToolTimeout, match=r"say took longer than 0\.05 seconds"):
            await registry.run("say", {})
    assert stopped.is_set()


async def test_a_tool_without_a_limit_gets_the_registrys() -> None:
    slow = make(_hang, name="slow")
    registry = ToolRegistry([Holder(slow)], timeout_s=0.05)
    async with asyncio.timeout(5):
        with pytest.raises(ToolTimeout):
            await registry.run("slow", {})


async def test_a_tools_own_timeout_is_not_its_limit() -> None:
    async def socket(_: Word) -> ToolResult:
        raise TimeoutError("socket")

    with pytest.raises(TimeoutError, match="socket"):
        await ToolRegistry([Holder(make(socket))]).run("say", {})


async def test_wrong_arguments_never_reach_the_tool() -> None:
    with pytest.raises(ToolInputError, match="word"):
        await ToolRegistry([Holder(make(_break))]).run("say", {"word": 5})


# --- the kit ----------------------------------------------------------------------------------


async def test_the_kit_passes_a_good_tool() -> None:
    assert await assert_tool_contract(make(), {"word": "hi"}) == GOOD


LEAKY = ToolResult(
    summary="Oil up", data={"title": "Oil up"}, source="test", untrusted_text=["Oil up"]
)


class Loose(Word):
    model_config = ConfigDict(extra="ignore")


@pytest.mark.parametrize(
    ("tool", "problem"),
    [
        (make(_hang, timeout_s=0.05), "longer than 0.05 seconds"),
        (make(_break), "let RuntimeError out"),
        (make(_refuse), "Not today"),
        (make(_returns({"summary": "x"})), "returned dict"),
        (make(_returns(GOOD.model_copy(update={"summary": " "}))), "no summary"),
        (make(_returns(GOOD.model_copy(update={"source": ""}))), "came from"),
        (make(_returns(GOOD.model_copy(update={"as_of": "2026-12-23T09:15:00"}))), "zone"),
        (make(_returns(GOOD.model_copy(update={"as_of": "yesterday"}))), "zone"),
        (make(_returns(GOOD.model_copy(update={"data": {"x": float("nan")}}))), "plain JSON"),
        (make(_returns(GOOD.model_copy(update={"data": {"x": object()}}))), "plain JSON"),
        (make(_returns(GOOD.model_copy(update={"untrusted_text": ["news"]}))), "not in its data"),
        (make(_returns(LEAKY)), "in its summary"),
        (make(name="Say it"), "snake_case"),
        (make(description=""), "no description"),
        (make(timeout_s=0), "above 0"),
        (make(input_model=dict), "ToolInput"),
        (make(input_model=Loose), "unknown argument"),
    ],
)
async def test_the_kit_names_what_is_wrong(tool: Tool, problem: str) -> None:
    async with asyncio.timeout(5):
        with pytest.raises(AssertionError, match=problem):
            await assert_tool_contract(tool)


async def test_the_built_in_tools_keep_the_contract(demo: SyntheticProvider) -> None:
    account = PaperAccount(demo, clock=SessionClock(demo))
    registry = ToolRegistry(
        [MarketConnector(demo), ResearchConnector(demo), PaperConnector(account)]
    )
    order = account.place_order(OrderTicket(symbol="ZELQORA", side="BUY", quantity=1))
    calls: dict[str, dict[str, Any]] = {
        "list_instruments": {},
        "get_price_history": {"symbol": "ZELQORA", "days": 30},
        "get_market_overview": {},
        "get_market_regime": {},
        "run_backtest": {},
        "get_factor_ic": {"factor": "roc20"},
        "get_paper_account": {},
        "draft_paper_order": {"symbol": "ZELQORA", "side": "BUY", "quantity": 1},
        "cancel_paper_order": {"order_id": order.id},
    }
    assert set(calls) == {tool.name for tool in registry.tools()}
    for name, arguments in calls.items():
        await assert_tool_contract(registry.get(name), arguments)


async def test_a_connector_is_asked_for_its_tools_once() -> None:
    """Some build a model for each tool when asked, and every list of tools needs the names."""

    class Counting:
        name, title = "counting", "Counting"
        asked = 0

        def tools(self) -> list[Tool]:
            self.asked += 1
            return [Tool("say_it", "Says it.", Word, _good)]

        async def status(self) -> tuple[Health, str]:
            return Health.OK, "Fine."

    connector = Counting()
    registry = ToolRegistry([connector])
    assert [status.tools for status in await registry.statuses()] == [["say_it"]]
    assert registry.owners() == {"say_it": "counting"}
    assert [tool.name for tool in registry.tools()] == ["say_it"]
    registry.switch_off("counting")
    assert registry.tools() == [] and registry.knows("say_it")
    with pytest.raises(ToolUnavailable):
        registry.get("say_it")
    assert connector.asked == 1
    registry.put(connector)
    assert registry.get("say_it").name == "say_it"
