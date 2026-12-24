from __future__ import annotations

import pytest
from harness.brokers import all_brokers
from harness.brokers.testing import assert_broker_contract
from harness.market import SyntheticProvider


async def test_every_connector_reads_and_cannot_write() -> None:
    brokers = all_brokers(SyntheticProvider())
    assert brokers[0].currencies == ("INR",)  # India first
    for broker in brokers:
        assert (await assert_broker_contract(broker, "practice")).holdings


async def test_a_connector_that_can_order_fails_the_contract() -> None:
    broker = all_brokers(SyntheticProvider())[0]
    broker.place_order = lambda: None  # type: ignore[attr-defined]
    with pytest.raises(AssertionError, match="must only read"):
        await assert_broker_contract(broker, "practice")
