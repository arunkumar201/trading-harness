"""Paper orders that fill at sample prices within seconds, whichever process writes the account."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from api_support import PROVIDER, Client, Connect, until
from harness.calendar import IST
from harness.intraday import OpenSession, Trade
from harness.market import SyntheticProvider
from harness.testing import FrameProvider, SessionClock, frame
from harness_api.core.india import indian_rules
from harness_api.db import AuditRow
from harness_api.intraday import SampleTrades, sample_trades
from harness_api.market.feed import SampleSessions, sample_feed, sample_feed_over
from harness_api.paper import PaperService
from harness_api.settings import Settings
from harness_market import Flag, InstrumentId, MarketFeed, Phase, Quality, Quote
from harness_market.providers import SampleSource
from sqlalchemy import select
from test_paper_api import ACCOUNT, ORDER, ORDERS, CoreProcess

FAST = {"live_sample_ticks_per_second": 2000}


async def _filled(client: Client, order_id: str) -> dict[str, Any]:
    found: dict[str, Any] = {}

    async def done() -> bool:
        orders = (await client.get(ORDERS)).json()["orders"]
        found.update(next(o for o in orders if o["id"] == order_id))
        return bool(found["status"] == "COMPLETE")

    await until(done, 30)
    return found


async def test_a_market_order_fills_in_seconds(
    connect: Connect, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = datetime.now(UTC)  # practise on the last session of the test's own prices
    monkeypatch.setattr(
        "harness_api.market.feed.practice_clock",
        lambda: lambda: TEN + (datetime.now(UTC) - started),
    )
    async with connect(**FAST) as client:

        async def offered() -> bool:
            return (await client.get(ACCOUNT)).json()["fills_in"] != "CLOSE"

        await until(offered, 30)
        before = (await client.get(ACCOUNT)).json()
        placed = (await client.post(ORDERS, json=ORDER)).json()
        assert (placed["status"], placed["fills_in"]) == ("OPEN", "PRACTICE")
        assert placed["fills_on"] == before["as_of"] == "2026-12-18"
        done = await _filled(client, placed["id"])
        assert done["filled_at"] > placed["placed_at"]
        assert (done["fills_in"], done["synthetic"]) == ("PRACTICE", True)
        after = (await client.get(ACCOUNT)).json()
        assert Decimal(after["cash"]) < Decimal(before["cash"])
        assert after["positions"][0]["sellable_quantity"] == 0
        async with client.services.sessions() as session:
            actions = list(await session.scalars(select(AuditRow.action)))
        assert actions.count("order.fill") == 1  # and no row for each look

        stop = {"engaged": True, "reason": "Lunch"}
        limit = {**ORDER, "order_type": "LIMIT", "price": 100}
        waiting = (await client.post(ORDERS, json=limit)).json()
        assert waiting["status"] == "OPEN"
        stopped = (await client.post("/api/v1/paper/kill-switch", json=stop)).json()
        assert stopped["orders"][0]["status"] == "CANCELLED"
        assert (await client.post(ORDERS, json=ORDER)).json()["status"] == "REJECTED"


async def test_without_the_setting_an_order_waits_for_the_close(connect: Connect) -> None:
    async with connect(practice_fills=False, **FAST) as client:
        assert client.services.paper.trades is None
        placed = (await client.post(ORDERS, json=ORDER)).json()
        assert (placed["status"], placed["fills_in"]) == ("OPEN", "CLOSE")


class Given:
    """Trades that the test makes, a second after the clock's last time."""

    def __init__(self, paper: PaperService, price: Decimal) -> None:
        self.paper, self.price, self.asked = paper, price, 0

    def session(self) -> OpenSession | None:
        return OpenSession(PROVIDER.last_session(), practice=True)

    def of(self, symbols: Iterable[str], /) -> dict[str, Trade]:
        self.asked += 1
        return {symbol: Trade(self.price, self.paper._clock()) for symbol in symbols}


async def test_core_fills_orders_and_the_halt_file_stops_it(
    database_url: str, monkeypatch: pytest.MonkeyPatch, connect: Connect
) -> None:
    monkeypatch.setattr("harness_api.core.service.LOOK_SECONDS", 0.05)
    process = CoreProcess(database_url)
    paper = process.core.paper
    paper.rules = indian_rules(PROVIDER, None)
    closes = PROVIDER.raw_closes(["ZELQORA"], start=PROVIDER.last_session())
    price = Decimal(str(round(float(closes.iloc[-1, 0]), 2)))
    paper.trades = given = Given(paper, price * 2)
    await process.start()
    try:
        async with connect(
            core=process, core_url="http://core.test", core_secret="test-only-" + "x" * 32
        ) as client:
            low = {**ORDER, "order_type": "LIMIT", "price": 105}
            placed = (await client.post(ORDERS, json=low)).json()
            assert (placed["status"], placed["fills_in"]) == ("OPEN", "PRACTICE")

            async def looked() -> bool:
                return given.asked > 2

            await until(looked)
            assert (await client.get(ORDERS)).json()["orders"][0]["status"] == "OPEN"
            given.price = Decimal(104)
            assert (await _filled(client, placed["id"]))["average_price"] == "104.00"

            given.price = price * 2
            waiting = (await client.post(ORDERS, json=low)).json()
            process.core.halt._file.write_text("Lunch")
            given.price = Decimal(104)

            async def stopped() -> bool:
                account = (await client.get(ACCOUNT)).json()
                return bool(account["trading_state"] == "HALTED")

            await until(stopped)
            orders = (await client.get(ORDERS)).json()["orders"]
            assert next(o for o in orders if o["id"] == waiting["id"])["status"] == "CANCELLED"
    finally:
        await process.stop()


# --- which prices count -------------------------------------------------------------------------

ONE = InstrumentId.of("ZELQORA")
TEN = datetime(2026, 12, 18, 10, 0, tzinfo=IST)


def _feed(**changes: Any) -> MarketFeed:
    """A feed whose clock shows 10:00 on the last session, with one price of two seconds ago."""
    feed = MarketFeed(SampleSource(PROVIDER, clock=lambda: TEN), [ONE], clock=lambda: TEN)
    made = TEN - timedelta(seconds=2)
    given = {"flags": frozenset({Flag.SYNTHETIC}), "quality": Quality.SIMULATED, "seq": 1}
    quote = {"exchange_ts": made, "received_ts": made, "phase": Phase.CONTINUOUS} | given | changes
    feed.last_received = made
    feed.hub.publish_quote(
        Quote(instrument=ONE, price=Decimal(106), source="sample", day_volume=1, **quote)
    )
    return feed


def test_a_price_is_as_old_by_the_account_s_clock_as_by_the_feed_s() -> None:
    evening = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)
    trades = SampleTrades(_feed(), lambda: evening)
    assert trades.session() == OpenSession(date(2026, 12, 18), practice=True)
    assert trades.of(["ZELQORA", "NIVARA"]) == {
        "ZELQORA": Trade(Decimal(106), evening - timedelta(seconds=2))
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"flags": frozenset()},  # a real price
        {"received_ts": TEN - timedelta(minutes=2)},
        {"phase": Phase.PRE_OPEN},
    ],
)
def test_other_prices_fill_nothing(changes: dict[str, Any]) -> None:
    trades = SampleTrades(_feed(**changes), lambda: TEN)
    assert (trades.session(), trades.of(["ZELQORA"])) == (None, {})


def test_a_suspect_price_fills_nothing() -> None:
    trades = SampleTrades(_feed(quality=Quality.SUSPECT), lambda: TEN)
    assert trades.of(["ZELQORA"]) == {}


def test_real_prices_get_no_sample_trades() -> None:
    real = FrameProvider(frame({"A": [100]}))
    clock = SessionClock(real)
    assert sample_trades(real, Settings(), _feed(), clock) is None
    assert sample_trades(SyntheticProvider(), Settings(), _feed(), clock) is not None


@pytest.mark.parametrize(
    ("feed", "now", "over"),
    [
        ("2026-12-21T11:00", "2026-12-21T11:00", False),  # the open market
        ("2026-12-21T15:31", "2026-12-21T15:31", True),  # it has closed: practise from now on
        ("2026-12-21T10:30", "2026-12-21T20:00", False),
        ("2026-12-21T15:31", "2026-12-22T01:01", True),  # practise again
        ("2026-12-21T12:00", "2026-12-22T09:16", True),  # the market has opened
    ],
)
def test_when_a_new_sample_feed_starts(feed: str, now: str, over: bool) -> None:
    first, second = (datetime.fromisoformat(t).replace(tzinfo=IST) for t in (feed, now))
    assert sample_feed_over(first, second) is over


async def test_without_a_market_process_a_new_sample_session_takes_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = sample_feed(PROVIDER, 50.0)
    assert first is not None
    sessions = SampleSessions(PROVIDER, 50.0, first)
    hub = sessions.hub
    monkeypatch.setattr("harness_api.market.feed._HOURS_SECONDS", 0.05)
    over = iter([True])
    monkeypatch.setattr("harness_api.market.feed.sample_feed_over", lambda *_: next(over, False))
    running = asyncio.create_task(sessions.run())
    try:
        async with asyncio.timeout(60):
            while sessions._feed is first or not hub.latest:  # noqa: ASYNC110
                await asyncio.sleep(0.05)
    finally:
        running.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await running
    assert sessions.hub is hub  # listeners keep the one they subscribed to
