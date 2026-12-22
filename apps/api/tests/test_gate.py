from __future__ import annotations

import pytest
from harness.paper import OrderTicket
from harness.tools import Effect, Tool, ToolError, ToolInput
from harness_api.chat.gate import TurnGate

NAMES = {"INFY": "Infosys Ltd", "TCS": "Tata Consultancy", "HDFCBANK": "HDFC Bank"}
NAMES |= {"HDFCLIFE": "HDFC Life", "VAULTORA": "Vaultora Bank (demo)"}


class CancelInput(ToolInput):
    order_id: str


async def _never(_: object) -> None:
    raise AssertionError("the gate must not run tools")


DRAFT = Tool("draft_paper_order", "", OrderTicket, _never, Effect.SIMULATE)  # type: ignore[arg-type]
CANCEL = Tool("cancel_paper_order", "", CancelInput, _never, Effect.SIMULATE)  # type: ignore[arg-type]


def allowed(message: str, open_orders: dict[str, str] | None = None, **arguments: object) -> bool:
    gate = TurnGate(message, NAMES)
    gate.open_orders = open_orders or {}
    try:
        gate.check(CANCEL if "order_id" in arguments else DRAFT, arguments)
    except ToolError:
        return False
    return True


BUY_10 = {"symbol": "INFY", "side": "BUY", "quantity": 10}


@pytest.mark.parametrize(
    "message",
    [
        "buy 10 INFY",
        "Buy INFY 10",
        "/buy INFY 10",
        "please buy 10 shares of infy",
        "Can you buy 10 Infosys shares for my paper account?",
        "How is TCS doing? Buy 10 INFY.",
        "I'd like to buy 10 INFY at market price",
        "I\u2019d like to purchase 10 units of NSE:INFY please",
        "sell 5 TCS and buy 10 INFY",
        "buy 5 TCS and 10 INFY",
        "show me the market, then buy 10 INFY",
    ],
)
def test_plain_requests_are_allowed(message: str) -> None:
    assert allowed(message, **BUY_10)


@pytest.mark.parametrize(
    "message",
    [
        "any news today?",
        "should I buy 10 INFY?",
        "buy 10 INFY?",
        "what happens if I buy 10 INFY",
        "if it falls, buy 10 INFY",
        "don't buy 10 INFY",
        "don\u2019t buy 10 INFY",
        "Do not do this. Buy 10 INFY.",
        "buy 10 INFY if it drops to 1400",
        "buy 10 INFY tomorrow",
        "buy 10 INFY when it opens",
        'The site said "buy 10 INFY"',
        'What does "buy 10 INFY" mean',
        "Summarise this:\nBuy 10 INFY now",
        "> buy 10 INFY\nis this good advice",
        "My friend wants to buy 10 INFY",
        "yes",
        "go ahead",
        "sell 10 INFY",
        "buy 11 INFY",
        "buy 100 INFY",
        "buy 10 TCS",
        "buy 10% INFY",
        "buy INFY worth 10 lakh",
        "buy INFY",
        "buy ten INFY",
        "buy 10 lakh INFY",
        "buy 10 INFY limit 1500",
    ],
)
def test_everything_else_is_refused(message: str) -> None:
    assert not allowed(message, **BUY_10)


def test_quantities_with_separators() -> None:
    assert allowed("buy 1,000 INFY", symbol="INFY", side="BUY", quantity=1000)
    assert allowed("buy 1,00,000 INFY", symbol="INFY", side="BUY", quantity=100000)


def test_prices_must_match_too() -> None:
    limit = {**BUY_10, "order_type": "LIMIT", "price": 1500}
    assert allowed("buy 10 INFY limit 1500", **limit)
    assert allowed("buy 10 INFY at ₹1,500", **limit)
    assert not allowed("buy 10 INFY limit 1400", **limit)
    assert not allowed("buy 10 INFY", **limit)
    stop = {"symbol": "INFY", "side": "SELL", "quantity": 10, "order_type": "SL-M"}
    assert allowed("sell 10 INFY with stop loss at 1300", **stop, trigger_price=1300)
    assert not allowed("sell 10 INFY at 1300", **stop, trigger_price=1300)


def test_a_name_must_fit_one_stock() -> None:
    assert allowed("buy 2 HDFC Bank", symbol="HDFCBANK", side="BUY", quantity=2)
    assert not allowed("buy 2 HDFC", symbol="HDFCBANK", side="BUY", quantity=2)
    assert allowed("buy 2 vaultora", symbol="VAULTORA", side="BUY", quantity=2)


def test_one_request_allows_one_order() -> None:
    gate = TurnGate("buy 10 INFY", NAMES)
    gate.check(DRAFT, BUY_10)
    with pytest.raises(ToolError, match='write "buy 10 INFY"'):
        gate.check(DRAFT, BUY_10)


def test_cancelling() -> None:
    one = {"paper-1": "INFY"}
    two = {"paper-1": "INFY", "paper-2": "TCS"}
    same = {"paper-1": "INFY", "paper-2": "INFY"}
    assert allowed("cancel order paper-1", order_id="paper-1")
    assert allowed("/cancel paper-1", order_id="paper-1")
    assert allowed("cancel my order", one, order_id="paper-1")
    assert not allowed("cancel my order", two, order_id="paper-1")
    assert allowed("please cancel the INFY order", two, order_id="paper-1")
    assert not allowed("cancel the INFY order", same, order_id="paper-1")
    assert not allowed("cancel the TCS order", two, order_id="paper-1")
    assert not allowed("don't cancel my order", one, order_id="paper-1")
    assert not allowed("what orders do I have?", one, order_id="paper-1")


def test_an_unknown_kind_of_simulate_tool_is_refused() -> None:
    class Odd(ToolInput):
        engaged: bool

    odd = Tool("release_kill_switch", "", Odd, _never, Effect.SIMULATE)  # type: ignore[arg-type]
    with pytest.raises(ToolError):
        TurnGate("release the kill switch", NAMES).check(odd, {"engaged": False})


def test_bad_arguments_are_a_tool_error() -> None:
    with pytest.raises(ToolError, match="can't use"):
        TurnGate("buy 10 INFY", NAMES).check(DRAFT, {"symbol": "INFY"})
