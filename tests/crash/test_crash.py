"""Kill core again and again in one replayed day, and check that no trade was lost or doubled.

    uv run --all-packages pytest tests/crash --kills 100

Every kill is a real SIGKILL of the real process, on PostgreSQL and Redis in Docker. The seed is
printed, and ``--seed`` runs the same schedule again.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from api_support import until
from core_support import PERSON, check_the_books, empty, one, rows
from day import Day, Result, schedule, strategy
from harness.events import parse
from harness.sample import read_trades
from harness_api.context import set_caller
from harness_api.core.envelopes import to_envelope
from harness_api.core.points import POINTS
from harness_api.core.reconcile import examine
from harness_api.db import create_sessions
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration


@pytest.fixture
async def engine(postgres_server: str) -> AsyncIterator[AsyncEngine]:
    engine = await empty(postgres_server)
    yield engine
    await engine.dispose()


async def play(
    engine: AsyncEngine, folder: Path, redis: Any, kills: int, seed: int
) -> tuple[Day, Result]:
    set_caller(PERSON)
    day = Day(engine, folder, redis.url)
    try:
        result = await day.run(schedule(kills, seed, len(read_trades())))
        await check(engine, redis.url, result)
        return day, result
    finally:
        day.end()


async def check(engine: AsyncEngine, redis_url: str, result: Result) -> None:
    async def at_rest() -> bool:  # the last orders expire, and the last events go out
        return not await one(engine, UNFINISHED) and not await one(engine, WAITING)

    await until(at_rest, 60)

    # No fill was lost, and none is there twice. The ids are the table's key, so count shares.
    fills = {row[0]: tuple(row) for row in await rows(engine, FILLS)}
    for fill_id, fill in result.seen.items():
        assert fills.get(fill_id) == fill, f"fill {fill_id} was lost or changed"
    assert await rows(engine, TOO_MUCH) == []
    assert await one(engine, "SELECT count(*) = count(DISTINCT idempotency_key) FROM orders")

    # Cash and holdings, worked out here from the fills alone.
    cash, held = Decimal(1_000_000), dict[str, int]()
    for name, side, quantity, price, charges in await rows(engine, TRADED):
        sign = 1 if side == "BUY" else -1
        cash -= sign * quantity * price + charges
        held[name] = held.get(name, 0) + sign * quantity
    saved_cash = await one(engine, "SELECT (state->>'cash')::numeric FROM paper_accounts")
    assert saved_cash == cash
    stored = {
        r[0]: r[1] for r in await rows(engine, "SELECT instrument_id, quantity FROM positions")
    }
    assert stored == {name: shares for name, shares in held.items() if shares}
    assert await one(engine, "SELECT sum(amount) FROM ledger_lines") == 0
    await check_the_books(engine)
    async with create_sessions(engine)() as session:
        report = await examine(session, "default-synthetic")
    assert report.differences == ()
    state = "SELECT state->'trading_state'->>'state' FROM paper_accounts"
    assert await one(engine, state) == "ACTIVE"

    # What other processes heard is what was saved: nothing more, nothing less, nothing else.
    redis = Redis.from_url(redis_url)
    heard = [parse(f[b"data"]) for _, f in await redis.xrange("harness:bus:orders")]
    await redis.aclose()
    told = {
        r[0]: to_envelope(r[1]) for r in await rows(engine, "SELECT event_id, payload FROM outbox")
    }
    for event in heard:
        assert told.get(str(event.event_id)) == event, "an event was published that was not saved"
    assert {str(event.event_id) for event in heard} == told.keys()
    # The account counts its events, so one that was never written leaves a gap.
    made = await one(engine, "SELECT (state->>'events_made')::int FROM paper_accounts")
    numbers = sorted({event.sequence for event in heard})
    assert numbers == list(range(1, made + 1)), "an event was lost"


FILLS = "SELECT id, order_id, quantity, price, charges FROM fills"
TRADED = """
    SELECT o.instrument_id, o.side, f.quantity, f.price, f.charges
    FROM fills f JOIN orders o ON o.id = f.order_id
"""
TOO_MUCH = """
    SELECT o.id FROM orders o JOIN fills f ON f.order_id = o.id GROUP BY o.id
    HAVING sum(f.quantity) > o.quantity
        OR (o.state = 'FILLED') <> (sum(f.quantity) = o.quantity)
"""
UNFINISHED = """
    SELECT count(*) FROM orders
    WHERE state IN ('SUBMITTED', 'ACCEPTED', 'PARTIALLY_FILLED', 'UNKNOWN')
"""
WAITING = "SELECT count(*) FROM outbox WHERE published_at IS NULL"


def test_the_same_seed_gives_the_same_kills() -> None:
    assert schedule(100, 1, 15_000) == schedule(100, 1, 15_000)
    assert schedule(100, 1, 15_000) != schedule(100, 2, 15_000)
    planned = schedule(100, 1, 15_000)
    assert [k.at for k in planned] == sorted({k.at for k in planned})
    assert {k.how for k in planned} == {*POINTS, None}
    assert {k.how for k in schedule(10, 1, 15_000)} == {*POINTS, None}


def test_the_strategy_sends_at_least_200_orders() -> None:
    orders = strategy(read_trades())
    assert len(orders) >= 200
    assert {o.ticket.order_type for o in orders.values()} == {"MARKET", "LIMIT", "SL", "SL-M"}


async def test_kills_lose_and_double_nothing(
    engine: AsyncEngine,
    redis_server: Any,
    tmp_path: Path,
    request: pytest.FixtureRequest,
    capsys: pytest.CaptureFixture[str],
) -> None:
    kills, seed = request.config.getoption("--kills"), request.config.getoption("--seed")
    with capsys.disabled():
        print(f"\n{kills} kills with --seed {seed}")
    _, result = await play(engine, tmp_path, redis_server, kills, seed)
    fills = await one(engine, "SELECT count(*) FROM fills")
    states = await rows(engine, "SELECT state, count(*) FROM orders GROUP BY 1 ORDER BY 1")
    with capsys.disabled():
        print(f"killed: {dict(result.kills)}, {sum(result.kills.values())} in all")
        print(
            f"orders sent: {result.sent}, fills: {fills}, orders by end: {dict(map(tuple, states))}"
        )
    assert sum(result.kills.values()) == kills
    # The same number as a day without kills sends: see the test below.
    assert result.sent == len(strategy(read_trades()))


async def test_a_day_without_kills(engine: AsyncEngine, redis_server: Any, tmp_path: Path) -> None:
    _, result = await play(engine, tmp_path, redis_server, 0, 0)
    assert result.sent == len(strategy(read_trades()))
    taken = "SELECT count(*) FROM orders WHERE state <> 'DENIED' AND idempotency_key LIKE 'crash-%'"
    assert await one(engine, taken) >= 200


@pytest.mark.parametrize(
    ("bug", "said"),
    [
        ("publish_before_commit", "an event was published that was not saved"),
        ("events_saved_later", "an event was lost"),
    ],
)
async def test_a_planted_bug_is_found(
    engine: AsyncEngine,
    redis_server: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    bug: str,
    said: str,
) -> None:
    monkeypatch.setenv("REPLAY_BUG", bug)
    with pytest.raises(AssertionError) as found:
        await play(engine, tmp_path, redis_server, 6, 54)
    assert found.value.args[0].startswith(said)
