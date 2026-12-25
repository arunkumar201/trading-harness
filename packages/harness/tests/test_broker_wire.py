from __future__ import annotations

import httpx
import pytest
from harness.brokers.errors import OutcomeUnknown
from harness.brokers.wire import Wire, new_client


@pytest.mark.parametrize("status", [408, 500, 504])
async def test_a_change_that_timed_out_is_unknown_and_is_sent_once(status: int) -> None:
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(status)

    wire = Wire(
        "A broker",
        "https://broker.example",
        ("POST /orders",),
        new_client(httpx.MockTransport(answer)),
    )
    with pytest.raises(OutcomeUnknown):
        await wire.request("POST", "/orders", form={"quantity": "1"})
    assert len(sent) == 1
