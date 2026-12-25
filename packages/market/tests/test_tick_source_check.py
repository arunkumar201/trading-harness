import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from harness_market.ids import InstrumentId
from harness_market.providers.replay import ReplaySource
from harness_market.providers.sample import SampleSource
from harness_market.session import IST
from harness_market.testing import ContractError, check_tick_source
from harness_market.types import Tick

INFY = InstrumentId("NSE:INFY")
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=IST)
GOOD = Tick(INFY, Decimal("1500.05"), 10, NOW, NOW, "fake", seq=1)


class Fake:
    name = "fake"
    synthetic = False

    def __init__(self, tick: Tick = GOOD, *, opens: int = 2) -> None:
        self.tick = tick
        self.opens = opens

    async def stream(self, instruments: Sequence[InstrumentId]) -> AsyncIterator[Tick]:
        self.opens -= 1
        if self.opens >= 0:
            yield self.tick
        await asyncio.sleep(60)  # connected, and quiet from here on


async def test_the_sources_in_this_package_pass() -> None:
    sample = SampleSource(ticks_per_second=1000)
    assert len(await check_tick_source(sample, sample.instruments()[:3], wait=5)) == 20
    await check_tick_source(ReplaySource([GOOD]), [INFY])
    await check_tick_source(Fake(), [INFY], wait=0.05)


@pytest.mark.parametrize(
    ("broken", "what"),
    [
        ({"price": 1500.05}, "not a Decimal"),
        ({"price": Decimal(0)}, "not a Decimal"),
        ({"instrument": InstrumentId("NSE:TCS")}, "not asked"),
        ({"synthetic": True}, "mixed up"),
        ({"quantity": -1}, "not a count"),
        ({"exchange_ts": NOW + timedelta(minutes=1)}, "from the future"),
        ({"source": ""}, "names no source"),
    ],
)
async def test_a_broken_source_fails(broken: dict[str, Any], what: str) -> None:
    with pytest.raises(ContractError, match=what):
        await check_tick_source(Fake(replace(GOOD, **broken)), [INFY], wait=0.05)


@pytest.mark.parametrize(
    ("opens", "what"), [(0, "no tick arrived"), (1, "after the stream was opened again")]
)
async def test_a_source_that_stays_silent_fails(opens: int, what: str) -> None:
    with pytest.raises(ContractError, match=what):
        await check_tick_source(Fake(opens=opens), [INFY], wait=0.05)
