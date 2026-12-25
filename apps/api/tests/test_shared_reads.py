"""Many people who look at the account at once share a read, and never see less than they would."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

import pytest
from api_support import Client
from harness.paper import PaperAccount
from harness_api.context import Caller, acting_as
from harness_api.core.paper import ReadPaperService
from harness_api.paper import PaperService

ORDER = {"symbol": "ZELQORA", "side": "BUY", "quantity": 2, "client_order_id": "one"}


class Slow:
    """Holds each read of the account until it is let go, and counts them."""

    def __init__(self, paper: PaperService, monkeypatch: pytest.MonkeyPatch) -> None:
        self.reads, self.go = 0, threading.Event()
        self._counted = threading.Condition()
        rebuild = paper._rebuild

        def held(before: Any) -> PaperAccount:
            with self._counted:
                self.reads += 1
                self._counted.notify_all()
            assert self.go.wait(10)
            return rebuild(before)

        monkeypatch.setattr(paper, "_rebuild", held)

    async def until(self, reads: int) -> None:
        await asyncio.wait_for(asyncio.to_thread(self._waited, reads), 10)

    def _waited(self, reads: int) -> None:
        with self._counted:
            assert self._counted.wait_for(lambda: self.reads >= reads, 10)


async def test_whoever_asks_during_a_read_shares_the_next_one(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    paper = client.services.paper
    await paper.snapshot()
    slow = Slow(paper, monkeypatch)
    first = asyncio.create_task(paper.snapshot())
    await slow.until(1)
    rest = [asyncio.create_task(paper.snapshot()) for _ in range(20)]
    await asyncio.sleep(0.05)
    slow.go.set()
    seen = await asyncio.gather(first, *rest)
    assert slow.reads == 2
    assert all(one == seen[0] for one in seen)
    await paper.snapshot()
    assert slow.reads == 3  # nothing was kept


async def test_a_shared_read_has_every_order_saved_before_it_was_asked_for(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    ours = client.services.paper
    # Reads from the database that ``ours`` writes, as the API does beside ``core``.
    reader = ReadPaperService(ours.sessions, ours.provider, ours._audit, check_on_use=True)
    assert (await reader.snapshot()).orders == []
    slow = Slow(reader, monkeypatch)
    early = asyncio.create_task(reader.snapshot())
    await slow.until(1)  # it has read the saved account, without the order
    assert (await client.post("/api/v1/paper/orders", json=ORDER)).status_code == 200
    late = [asyncio.create_task(reader.snapshot()) for _ in range(5)]
    await asyncio.sleep(0.05)
    slow.go.set()
    assert (await early).orders == []
    for seen in await asyncio.gather(*late):
        assert [order.symbol for order in seen.orders] == ["ZELQORA"]


async def test_a_slow_equity_curve_does_not_hold_up_the_account(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    paper = client.services.paper
    began, go = threading.Event(), threading.Event()

    def slow(*_: Any, **__: Any) -> None:
        began.set()
        assert go.wait(10)

    monkeypatch.setattr("harness_api.paper.paper_performance", slow)
    curve = asyncio.create_task(paper.performance())
    try:
        assert await asyncio.to_thread(began.wait, 10)
        async with asyncio.timeout(5):
            assert (await paper.snapshot()).cash > 0 and await paper.risk()
        assert not curve.done()
    finally:
        go.set()
        await curve


async def test_one_that_gives_up_leaves_the_read_to_the_others(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    paper = client.services.paper
    slow = Slow(paper, monkeypatch)
    leaves, stays = (asyncio.create_task(paper.snapshot()) for _ in range(2))
    await slow.until(1)
    leaves.cancel()
    slow.go.set()
    assert (await stays).cash > 0


async def test_a_failed_read_is_told_to_all_and_not_remembered(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    paper = client.services.paper
    with monkeypatch.context() as broken:

        def fail(_: Any) -> PaperAccount:
            raise RuntimeError("broken")

        broken.setattr(paper, "_rebuild", fail)
        found = await asyncio.gather(*(paper.risk() for _ in range(3)), return_exceptions=True)
        assert [str(one) for one in found] == ["broken"] * 3
    assert (await paper.risk()).limits_version == 1


async def test_another_organisation_can_not_join_a_read(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    paper = client.services.paper
    slow = Slow(paper, monkeypatch)
    running = asyncio.create_task(paper.snapshot())
    await slow.until(1)
    joins = asyncio.create_task(paper.snapshot())
    await asyncio.sleep(0)
    with acting_as(Caller(organisation_id="beta")), pytest.raises(RuntimeError, match="another"):
        await paper.snapshot()
    slow.go.set()
    await asyncio.gather(running, joins)
