"""The share of the daily loss limit that ``core`` gives to Prometheus for DailyLossNearLimit."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import pytest
from api_support import until
from core_support import PRICE
from harness_api.core.fleet import DAILY_LOSS, Fleet, daily_loss_used
from harness_api.core.service import Core


def account(price: str, *, limit: Any = "30000.00") -> dict[str, Any]:
    """1000 shares bought at 100 in a session that started with 200,000."""
    return {
        "cash": "100000.00",
        "day_start_equity": "200000.00",
        "positions": {"A": {"quantity": 1000, "last_price": price}},
        "limits": {"max_daily_loss": limit},
    }


@pytest.mark.parametrize(
    ("price", "used"),
    [("100.00", "0"), ("110.00", "0"), ("76.01", "0.7997"), ("76.00", "0.8"), ("70.00", "1")],
)
def test_the_loss_is_a_share_of_the_limit(price: str, used: str) -> None:
    assert daily_loss_used(account(price)).quantize(Decimal("0.0001")) == Decimal(used)


def test_a_limit_saved_as_a_number_counts_too() -> None:
    assert daily_loss_used(account("76.00", limit=30000.0)) == Decimal("0.8")


class _Core:
    """What ``Fleet`` uses of a ``Core``, without its lease and database."""

    def __init__(self, organisation: str, state: Mapping[str, Any] | None) -> None:
        self.organisation_id, self.phase, self.is_ready = organisation, "ready", True
        saved = None if state is None else (1, state)
        self.lease = SimpleNamespace(account_id=organisation)
        self.paper = SimpleNamespace(saved=saved, books=SimpleNamespace(status="ok"))

    def ready(self) -> bool:
        return self.is_ready

    async def run(self, stop: asyncio.Event) -> None:
        await stop.wait()


async def test_the_metric_is_the_account_nearest_to_its_limit() -> None:
    others = {"b": _Core("b", account("75.00")), "c": _Core("c", None)}

    async def organisations() -> list[str]:
        return ["a", *others]

    first = cast("Core", _Core("a", account("97.00")))
    fleet = Fleet(first, lambda name: cast("Core", others[name]), organisations, look_every=0.01)
    stop = asyncio.Event()
    task = asyncio.create_task(fleet.run(stop))

    def shows(value: str) -> Any:
        async def now() -> bool:
            return DAILY_LOSS._value.get() == pytest.approx(float(value))

        return now

    try:
        await until(shows(str(Decimal(25) / 30)))
        others["b"].is_ready = False  # it says nothing about an account that it doesn't have
        await until(shows("0.1"))
    finally:
        stop.set()
        await task
        DAILY_LOSS.set(0)


@pytest.mark.parametrize(
    "broken",
    [{}, account("76.00") | {"limits": {}}, account("NaN"), account("no price"), {"positions": []}],
)
async def test_an_account_that_cant_be_read_stops_nothing(broken: dict[str, Any]) -> None:
    """The look that gives the metric also opens and closes accounts, for every customer."""
    others = {"b": _Core("b", broken), "c": _Core("c", account("75.00"))}
    wanted = ["a", "b"]

    async def organisations() -> list[str]:
        return wanted

    first = cast("Core", _Core("a", account("97.00")))
    fleet = Fleet(first, lambda name: cast("Core", others[name]), organisations, look_every=0.01)
    stop = asyncio.Event()
    task = asyncio.create_task(fleet.run(stop))

    async def opened() -> bool:
        return fleet.find("c") is not None and DAILY_LOSS._value.get() > 0.8

    try:
        await asyncio.sleep(0.05)  # it has looked at the broken one
        wanted.append("c")
        await until(opened)
    finally:
        stop.set()
        await task
        DAILY_LOSS.set(0)


@pytest.mark.integration
async def test_a_falling_price_shows_in_the_metrics_of_core(replayed: Any, engine: Any) -> None:
    core = replayed(engine.url.render_as_string(hide_password=False))
    await core.start()
    await core.trade(1)
    await core.place("one", 1800)
    await core.trade(100_000)

    async def used() -> float:
        shown = (await core.http.get("/metrics")).text
        return float(shown.split("\ncore_daily_loss_used_ratio ")[1].split()[0])

    async def near() -> bool:
        return await used() >= 0.8

    assert await used() < 0.1
    # 25,200 of the 30,000 it may lose, and the charges. The next order values the shares again.
    await core.trade(1, PRICE - 14)
    assert (await core.place("two"))["status"] == "OPEN"  # it only tells: trading goes on
    await until(near)
    assert await used() < 1
