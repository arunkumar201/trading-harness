"""Plays the same sessions in a backtest, in a paper account, and in paper trading through core."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from compare import Decision, Event, story
from core_support import ReplayedCore, rows
from day_fills import Market
from days import Play, close_of
from harness.calendar import IST
from harness.money import money
from harness.orders import OrderTicket, OrderView
from harness.paper import AccountSnapshot, OrderPreview, PaperAccount, RiskLimits
from harness.strategy import BarView, PortfolioView, Signal, Strategy
from harness.testing import SessionClock
from harness_api.core.commands import CancelOrder, PlaceOrder
from harness_api.core.india import IndianRules, indian_rules
from harness_backtest import ReplayProvider, TradingRun, run_backtest
from harness_backtest.engine import RunResult
from sqlalchemy.ext.asyncio import AsyncEngine


class Heard:
    """A strategy, with a note of what it signalled on each day."""

    def __init__(self, strategy: Strategy) -> None:
        self.id = strategy.id
        self.signals: dict[date, list[Signal]] = {}
        self._strategy = strategy

    def on_bar(self, bars: BarView, portfolio: PortfolioView) -> list[Signal] | None:
        found = self._strategy.on_bar(bars, portfolio)
        if found is not None:
            self.signals[bars.session] = list(found)
        return found

    def decisions(self, targets: dict[date, dict[str, float]]) -> dict[date, Decision]:
        return {day: Decision(self.signals[day], targets[day]) for day in self.signals}


def instrument_file(play: Play, folder: Path) -> Path | None:
    if play.instruments is None:
        return None
    path = folder / "instruments.csv"
    path.write_text(play.instruments)
    return path


def _rules(play: Play, folder: Path) -> IndianRules:
    return indian_rules(play.source(), instrument_file(play, folder))


def backtest(play: Play, folder: Path) -> tuple[RunResult, list[Event]]:
    strategy = Heard(play.strategy())
    result = run_backtest(
        play.source(), strategy, sizing=play.sizing, start=play.start, rules=_rules(play, folder)
    )
    events = [event.model_dump(mode="json") for event in result.events]
    return result, story(events, strategy.decisions(result.decisions), play.start)


def _step_through(
    run: TradingRun,
    play: Play,
    market: ReplayProvider,
    during: Callable[[date], None] = lambda day: None,
) -> dict[date, dict[str, float]]:
    """``during`` is what happens in each later session, before its close is known."""
    targets = {}
    for number, day in enumerate(play.days()):
        if number:
            during(day)
        market.advance_to(day)
        _, decided = run.step()
        if decided is not None:
            targets[day] = decided
    return targets


def paper_in_memory(play: Play, folder: Path) -> list[Event]:
    """The account that the API and core use, without a process or a database."""
    market, strategy = ReplayProvider(play.source(), play.start), Heard(play.strategy())
    account = PaperAccount(market, clock=SessionClock(market), rules=_rules(play, folder))
    run = TradingRun(account, market, strategy, sizing=play.sizing, automatic=False)
    targets = _step_through(run, play, market)
    events = [event.model_dump(mode="json") for event in account.drain_events()]
    return story(events, strategy.decisions(targets), play.start)


class ParityCore(ReplayedCore):
    entry = Path(__file__).with_name("parity_core.py")

    def __init__(
        self, url: str, folder: Path, name: str, play: Play, bug: str, redis_url: str = ""
    ) -> None:
        super().__init__(url, folder, redis_url)
        self._extra = {
            "PARITY_PLAY": name,
            "PARITY_BUG": bug,
            "PARITY_FILLS": "day" if redis_url else "",
            "PYTHONPATH": str(Path(__file__).parents[2] / "apps" / "api" / "tests"),
        }
        if (path := instrument_file(play, folder)) is not None:
            self._extra["INSTRUMENTS_FILE"] = str(path)

    def environment(self) -> dict[str, str]:
        return self._extra


class RemoteAccount:
    """What ``TradingRun`` needs of an account, asked of the core process.

    Orders and cancels are the same commands that the API sends. ``TradingRun`` isn't async, so it
    runs in a thread, and each call here waits for the answer.
    """

    def __init__(self, core: ParityCore, market: ReplayProvider) -> None:
        self._core, self._market = core, market
        self._loop = asyncio.get_running_loop()
        self._placed = 0

    def wait[T](self, asked: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(asked, self._loop).result(60)

    def _ask(self, method: str, path: str, **options: Any) -> bytes:
        reply = self.wait(self._core.http.request(method, path, **options))
        reply.raise_for_status()
        return reply.content

    def refresh(self) -> None:
        self._ask("POST", "/test/session", params={"day": self._market.last_session().isoformat()})

    def snapshot(self) -> AccountSnapshot:
        return AccountSnapshot.model_validate_json(self._ask("GET", "/test/account"))

    @property
    def limits(self) -> RiskLimits:
        return self.snapshot().limits

    def preview(self, ticket: OrderTicket, *, strategy_id: str | None = None) -> OrderPreview:
        assert strategy_id is None
        body = ticket.model_dump(mode="json")
        return OrderPreview.model_validate_json(self._ask("POST", "/test/preview", json=body))

    def place_order(self, ticket: OrderTicket, *, strategy_id: str | None = None) -> OrderView:
        assert strategy_id is None  # a command to core can't carry one
        self._placed += 1
        sent = self._core.client.send(PlaceOrder(ticket=ticket), f"parity-{self._placed}")
        return OrderView.model_validate(self.wait(sent))

    def cancel_order(self, order_id: str) -> OrderView:
        return OrderView.model_validate(
            self.wait(self._core.client.send(CancelOrder(order_id=order_id)))
        )


async def _trade(core: ParityCore, prices: Market, play: Play, day: date) -> None:
    """One session in which every stock trades at what will be its close, and then the close."""
    source = play.source()
    symbols = [i.symbol for i in source.instruments()]
    morning = datetime.combine(day, time(10), IST)
    closes = source.raw_closes(symbols, start=day, end=day).iloc[-1]
    for symbol, price in closes.dropna().items():
        prices.price(str(symbol), money(float(price)), morning)
    await prices.publish(core.http, morning)
    await prices.publish(core.http, close_of(day))  # by now the prices are old


async def paper_in_core(
    play: Play,
    name: str,
    engine: AsyncEngine,
    folder: Path,
    bug: str = "",
    redis_url: str = "",
) -> list[Event]:
    """Through the real process. The events are read from PostgreSQL, as it saved them.

    With ``redis_url`` the orders fill during the day, at prices sent over that Redis.
    """
    url = engine.url.render_as_string(hide_password=False)
    core = ParityCore(url, folder, name, play, bug, redis_url)
    prices = Market(redis_url) if redis_url else None
    try:
        await core.start(feed=False)
        market, strategy = ReplayProvider(play.source(), play.start), Heard(play.strategy())
        account = RemoteAccount(core, market)
        run = TradingRun(
            account,  # type: ignore[arg-type]
            market,
            strategy,
            sizing=play.sizing,
            automatic=False,
            pause=lambda _: None,  # the replay clock spaces the orders, as in the backtest
        )

        def during(day: date) -> None:
            if prices is not None:
                account.wait(_trade(core, prices, play, day))

        targets = await asyncio.to_thread(_step_through, run, play, market, during)
        if prices is not None:
            await prices.close()
        await core.http.aclose()
        await core.client.close()
    finally:
        core.end()
    saved = [row[0] for row in await rows(engine, "SELECT payload FROM outbox")]
    events = sorted(saved, key=lambda event: event["sequence"])
    return story(events, strategy.decisions(targets), play.start)
