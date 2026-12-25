"""The US market is closed by default: no list, search or chart may show a US share."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from api_support import PROVIDER, Client, Connect, until
from harness.domain import US_EXCHANGES

US_SHARES = ["NYSE:HARBYLUX", "NASDAQ:COBALTYN"]
INDIAN = PROVIDER.instruments()[0].symbol


@pytest.fixture
async def live(monkeypatch: pytest.MonkeyPatch, connect: Connect) -> AsyncIterator[Client]:
    monkeypatch.delenv("US_SAMPLE_MARKET", raising=False)
    async with connect(live_sample_ticks_per_second=40) as client:
        yield client


async def test_no_list_or_search_has_a_us_share(live: Client) -> None:
    for path in (
        "market/instruments",
        "market/screener?limit=5000",
        "market/overview",
        "leads",
        "analysis/scan?limit=200",
        "analysis/scan?text=harbylux",
        "analysis/scan?text=NYSE",
    ):
        answer = await live.get(f"/api/v1/{path}")
        assert answer.status_code == 200, (path, answer.text)
        for word in (*US_EXCHANGES, "HARBYLUX", "COBALTYN", "(sample)"):
            assert word not in answer.text, path


async def test_no_chart_opens_for_a_us_share(live: Client) -> None:
    charts = (
        "market/bars/{}",
        "market/bars/{}?interval=5m",
        "market/timeline/{}",
    )
    # The last one is an Indian share under a US exchange. It must not answer as the Indian one.
    for name in (*US_SHARES, "HARBYLUX", f"NYSE:{INDIAN}"):
        for path in (*charts, "analysis/stream?symbols={}"):
            answer = await live.get(f"/api/v1/{path.format(name)}")
            assert answer.status_code == 404, (path, name, answer.text)
    for path in charts:
        assert (await live.get(f"/api/v1/{path.format(INDIAN)}")).status_code == 200


async def test_live_prices_leave_a_us_share_out(live: Client) -> None:
    names = ",".join([*US_SHARES, f"NYSE:{INDIAN}", INDIAN])

    async def quoted() -> list[str]:
        answer = await live.get("/api/v1/market/quotes", params={"symbols": names})
        return [quote["symbol"] for quote in answer.json()["quotes"]]

    async def ready() -> bool:
        return bool(await quoted())

    await until(ready)
    assert await quoted() == [INDIAN]
