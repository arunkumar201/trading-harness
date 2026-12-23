"""Generous time budgets. They catch a tenfold slowdown, not small drift.

Run with ``-s`` to see the measured times.
"""

from __future__ import annotations

import time

import numpy as np
import pytest
from harness.connectors import MarketConnector, PaperConnector, ResearchConnector
from harness.market import SyntheticProvider
from harness.paper import OrderTicket, PaperAccount
from harness.testing import FrameProvider, SessionClock, frame
from harness.tools import ToolRegistry


def _account(provider: SyntheticProvider) -> PaperAccount:
    return PaperAccount(provider, clock=SessionClock(provider))


@pytest.mark.parametrize(
    ("tool", "arguments", "runs", "budget_ms"),
    [
        ("get_price_history", {"symbol": "ZELQORA", "days": 1100}, 100, 20),
        ("draft_paper_order", {"symbol": "ZELQORA", "side": "BUY", "quantity": 1}, 200, 5),
        ("run_backtest", {}, 10, 1500),
        ("get_market_overview", {}, 30, 100),
        ("get_market_regime", {}, 30, 100),
        ("get_factor_ic", {"factor": "roc20"}, 10, 1500),
    ],
)
async def test_warm_p95(
    demo: SyntheticProvider, tool: str, arguments: dict[str, object], runs: int, budget_ms: float
) -> None:
    registry = ToolRegistry(
        [MarketConnector(demo), ResearchConnector(demo), PaperConnector(_account(demo))]
    )
    await registry.run(tool, arguments)
    times = []
    for _ in range(runs):
        begin = time.perf_counter()
        await registry.run(tool, arguments)
        times.append((time.perf_counter() - begin) * 1000)
    p50, p95 = np.percentile(times, [50, 95])
    print(f"\n{tool}: p50 {p50:.2f} ms, p95 {p95:.2f} ms")
    assert p95 < budget_ms


def test_first_read_is_quick() -> None:
    begin = time.perf_counter()
    SyntheticProvider().last_session()
    took = (time.perf_counter() - begin) * 1000
    print(f"\nsynthetic prices built in {took:.1f} ms")
    assert took < 500


def test_order_and_reload_with_a_full_history() -> None:
    """The API loads, changes and saves the account for every request."""
    provider = FrameProvider(frame({"A": [100.0] * 1001}), 1)
    account = PaperAccount(provider, clock=SessionClock(provider))
    ticket = OrderTicket(symbol="A", side="BUY", quantity=1)
    times: dict[str, list[float]] = {"place": [], "save": [], "load": []}

    def timed(name: str, begin: float) -> None:
        times[name].append((time.perf_counter() - begin) * 1000)

    for _ in range(1000):
        begin = time.perf_counter()
        assert account.place_order(ticket).reason is None
        timed("place", begin)
        provider.advance()
    for _ in range(30):
        begin = time.perf_counter()
        state = account.to_state()
        timed("save", begin)
        begin = time.perf_counter()
        PaperAccount.from_state(state, provider)
        timed("load", begin)
    for name, budget_ms in (("place", 10), ("save", 100), ("load", 200)):
        p50, p95 = np.percentile(times[name], [50, 95])
        print(f"\n{name}, 1000 orders: p50 {p50:.2f} ms, p95 {p95:.2f} ms")
        assert p95 < budget_ms
