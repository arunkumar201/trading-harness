"""The loop: one session at a time, the same code for backtest and paper.

:class:`TradingRun` is what a paper trading job calls once per new session. :func:`run_backtest`
calls the same thing over past sessions. Each step moves the account to the new session, which fills
what was waiting, asks the strategy for signals, turns them into targets and orders with
:mod:`harness.construction`, and sends the orders. A buy that needs the cash from a sale waits until
the sale has filled.
"""

from __future__ import annotations

import json
import math
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field, is_dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction
from typing import Any, cast

import numpy as np
import pandas as pd
from harness.construction import Sizing, TargetPortfolio, build_targets, diff, equal_weight
from harness.domain import IndexMembers
from harness.events import DomainEvent
from harness.exchange import ExchangeRules
from harness.ledger import Entry
from harness.market import Instrument, MarketDataProvider
from harness.orders import Order
from harness.paper import AccountSnapshot, OrderTicket, OrderView, PaperAccount, RiskLimits
from harness.risk import ReasonCode
from harness.strategy import BarView, PortfolioView, Strategy
from harness.testing import SessionClock

from harness_backtest.account import DatedPaperAccount
from harness_backtest.bands import PriceBands
from harness_backtest.benchmark import equal_parts
from harness_backtest.replay import (
    IndexUniverse,
    ReplayProvider,
    charged,
    members_of,
    sessions,
    shown_on,
)
from harness_backtest.strategy import Pacer, Sent, submit
from harness_backtest.versions import Versions, versions_of

AccountFactory = Callable[[MarketDataProvider], PaperAccount]
OnSession = Callable[[int, int], None]  # sessions done, and how many there are


class TradingRun:
    """One strategy trading one account. A paper job calls :meth:`step` once per new session.

    A job that restarts saves ``account.to_state()`` and :meth:`to_state` together after each step,
    and loads both before the next one.

    Orders carry the strategy's id, so the account pauses it after its limit of automatic fills.
    ``automatic=False`` leaves the id off.
    """

    def __init__(
        self,
        account: PaperAccount,
        market: MarketDataProvider,
        strategy: Strategy,
        *,
        sizing: Sizing = equal_weight,
        automatic: bool = True,
        pause: Callable[[float], None] = time.sleep,
    ) -> None:
        self.account = account
        self.market = market
        self.strategy = strategy
        self.sizing = sizing
        self.strategy_id = strategy.id if automatic else None
        self._pacer = Pacer(pause)
        self._stepped: date | None = None
        self._own: set[str] = set()  # ids of this run's orders that may still be waiting
        # The last decision while some of its buys wait for sales, and the stocks already bought.
        self._targets: TargetPortfolio | None = None
        self._bought: set[str] = set()

    def to_state(self) -> dict[str, Any]:
        keep = getattr(self.strategy, "to_state", None)
        targets = self._targets
        return {
            "stepped": None if self._stepped is None else self._stepped.isoformat(),
            "own": sorted(self._own),
            "targets": None
            if targets is None
            else {symbol: str(weight) for symbol, weight in targets.weights.items()},
            "bought": sorted(self._bought),
            "strategy": None if keep is None else keep(),
        }

    def restore(self, state: Mapping[str, Any]) -> None:
        stepped = state["stepped"]
        self._stepped = None if stepped is None else date.fromisoformat(stepped)
        self._own = set(state["own"])
        targets = state["targets"]
        self._targets = (
            None
            if targets is None
            else TargetPortfolio({symbol: Decimal(weight) for symbol, weight in targets.items()})
        )
        self._bought = set(state["bought"])
        if state["strategy"] is not None:
            cast("Any", self.strategy).restore(state["strategy"])

    def step(self) -> tuple[list[Sent], dict[str, float] | None]:
        """Handle the market's newest session. Returns (orders sent now, targets decided now).

        A new decision replaces the orders still waiting from the one before. Sales go first. A
        buy the account can take now goes with them; the others wait until no sale is waiting.
        """
        day = self.market.last_session()
        if day == self._stepped:
            return [], None
        self._stepped = day
        self._pacer.reset()
        self.account.refresh()
        decided = self._decide()
        sent: list[Sent] = []
        if decided is not None:
            self._targets, self._bought = decided, set()
            self._cancel_waiting(sorted(self._waiting_symbols() | set(decided.weights)))
            sent = self._send([t for t in self._tickets(decided) if t.side == "SELL"])
        if self._targets is not None:
            sent += self._buy(self._targets)
        self._own = {o.id for o in self._waiting()}
        return sent, None if decided is None else {s: float(w) for s, w in decided.weights.items()}

    def _decide(self) -> TargetPortfolio | None:
        bars = BarView(self.market)
        signals = self.strategy.on_bar(bars, PortfolioView.of(self.account.snapshot()))
        if signals is None:
            return None
        return build_targets(signals, self.account.limits, bars=bars, sizing=self.sizing)

    def _buy(self, targets: TargetPortfolio) -> list[Sent]:
        selling = any(o.side == "SELL" for o in self._waiting())
        sent: list[Sent] = []
        for ticket in self._tickets(targets):
            if ticket.side != "BUY" or ticket.symbol in self._bought:
                continue
            if selling:
                self._pacer.wait(self.account)
                if not self.account.preview(ticket, strategy_id=self.strategy_id).allowed:
                    continue  # try again once the sales have brought in cash
            sent += self._send([ticket])
            self._bought.add(ticket.symbol)
        if not selling:
            self._targets, self._bought = None, set()
        return sent

    def _send(self, tickets: list[OrderTicket]) -> list[Sent]:
        sent = submit(
            self.account,
            self.market,
            tickets,
            strategy_id=self.strategy_id,
            pacer=self._pacer,
        )
        self._own |= {s.order.id for s in sent}
        return sent

    def _waiting(self) -> list[OrderView]:
        """This run's orders that haven't filled in full. A person's own are never touched."""
        orders = self.account.snapshot().orders
        return [o for o in orders if o.status in ("OPEN", "PARTIAL") and o.id in self._own]

    def _waiting_symbols(self) -> set[str]:
        return {o.symbol for o in self._waiting()}

    def _cancel_waiting(self, symbols: list[str]) -> None:
        # A stock with no price today keeps its order: it could not be placed again.
        prices = self._prices(symbols)
        for order in self._waiting():
            if math.isfinite(prices.get(order.symbol, math.nan)):
                self.account.cancel_order(order.id)

    def _prices(self, symbols: list[str]) -> dict[str, float]:
        if not symbols:
            return {}
        closes = self.market.raw_closes(symbols, start=self.market.last_session())
        return {} if closes.empty else {str(s): float(v) for s, v in closes.iloc[-1].items()}

    def _tickets(self, targets: TargetPortfolio) -> list[OrderTicket]:
        snapshot = self.account.snapshot()
        symbols = sorted({p.symbol for p in snapshot.positions} | set(targets.weights))
        return diff(targets, snapshot, self._prices(symbols))


@dataclass(frozen=True, slots=True)
class Filled:
    """One fill, as the account's ledger recorded it."""

    day: date
    symbol: str
    side: str
    quantity: int
    price: float
    charges: float
    slippage: float = 0.0  # rupees lost against the close it filled at


@dataclass(frozen=True, slots=True)
class Split:
    """A split or bonus of a stock that was held."""

    day: date
    symbol: str
    ratio: Fraction  # shares after for each share before


@dataclass(frozen=True)
class RunResult:
    equity: pd.Series[float]
    benchmark: pd.Series[float]  # daily returns, after costs
    decisions: dict[date, dict[str, float]]
    sent: list[Sent]
    fills: list[Filled]
    account: AccountSnapshot
    synthetic: bool
    source: str
    adjusted: bool
    cancelled: list[str]  # why orders that had been accepted never filled
    bands: PriceBands
    stopped_on: date | None  # the day a risk limit engaged the kill switch
    untraded: list[str]  # held at the end, with no price on the last day
    splits: list[Split]
    orders: list[OrderView]  # every order as it ended, refused ones too, in the order placed
    ledger: list[Entry]  # every entry, from the first session on
    versions: Versions
    spec: dict[str, Any]  # what the run was told, for its run card
    started_at: datetime  # by the wall clock, so not in to_state()
    finished_at: datetime
    members: dict[date, IndexMembers] = field(default_factory=dict)  # empty without a universe
    unpriced: list[str] = field(default_factory=list)  # members the source has no prices for
    blocked: dict[str, int] = field(default_factory=dict)
    """Fills that a circuit limit held back, by reason. An order counts again on each such day."""
    events: list[DomainEvent] = field(default_factory=list)
    """Everything the account did, in order. ``orders``, ``fills`` and ``ledger`` come from it."""
    rules: ExchangeRules | None = None
    starts_late: bool = False
    """It leaves out earlier days that it was asked for, since they have no charge rates."""

    @property
    def starting_cash(self) -> float:
        return float(self.account.starting_cash)

    @property
    def refusals(self) -> dict[str, int]:
        """How many orders the risk checks refused, by :class:`harness.risk.ReasonCode`."""
        codes = Counter(o.reason_code or "" for o in self.orders if o.status == "REJECTED")
        return dict(sorted(codes.items()))

    def to_state(self) -> dict[str, Any]:
        """Plain JSON values. Ledger money is exact, as strings."""
        days = [d.date().isoformat() for d in cast("pd.DatetimeIndex", self.equity.index)]
        return {
            "versions": asdict(self.versions),
            "spec": self.spec,
            "source": self.source,
            "synthetic": self.synthetic,
            "adjusted": self.adjusted,
            "equity": dict(zip(days, self.equity.tolist(), strict=True)),
            "benchmark": dict(zip(days, self.benchmark.tolist(), strict=True)),
            "decisions": {d.isoformat(): weights for d, weights in self.decisions.items()},
            "orders": [o.model_dump(mode="json") for o in self.orders],
            "refusals": self.refusals,
            "ledger": [entry.to_state() for entry in self.ledger],
            "account": self.account.model_dump(mode="json", exclude={"orders"}),
            "stopped_on": None if self.stopped_on is None else self.stopped_on.isoformat(),
            "untraded": self.untraded,
            "members": {d.isoformat(): m.model_dump(mode="json") for d, m in self.members.items()},
            "unpriced": self.unpriced,
            "blocked": self.blocked,
        }

    def to_json(self) -> str:
        """The same run gives the same text, byte for byte."""
        return json.dumps(self.to_state(), sort_keys=True, allow_nan=False)


def run_backtest(
    source: MarketDataProvider,
    strategy: Strategy,
    *,
    sizing: Sizing = equal_weight,
    start: date | None = None,
    end: date | None = None,
    starting_cash: float | Decimal = 1_000_000,
    limits: RiskLimits | None = None,
    bands: PriceBands | None = None,
    slippage_bps: float = 5.0,
    costs: str = "zerodha",
    account_factory: AccountFactory | None = None,
    universe: IndexUniverse | None = None,
    on_session: OnSession | None = None,
    rules: ExchangeRules | None = None,
) -> RunResult:
    """Replay ``strategy`` on ``source`` through the paper account.

    ``start`` is the first session the strategy is asked. Earlier prices stay visible to it. Days
    before the table of charges starts are left out, unless there is nothing to charge.

    With a ``universe``, ``market.instruments()`` gives the strategy only the index's members of
    each day. A strategy that names its own stocks is not limited by it; the report says so.

    ``costs`` names the broker whose brokerage applies; ``zero`` turns all charges off.
    ``on_session`` is called after each session. If it raises, the run ends there.
    ``rules`` are the exchange's rules that paper trading runs with. Give the same ones to get the
    same orders: with them an order ends with its session, and tick, lot, band and charges are those
    of the day. They can't be given with an ``account_factory``, which makes its own account.

    No person is there to resume a strategy, so the account's limit on automatic fills is not
    applied here; the report says when paper trading would have paused.
    """
    if rules is not None and account_factory is not None:
        raise ValueError("give the rules to the account that account_factory makes")
    started_at = datetime.now(UTC)
    asked = sessions(source, start, end)
    if not asked:
        raise ValueError("there are no sessions of prices in that range")
    days = asked if costs == "zero" and rules is None else charged(asked)
    members = {} if universe is None else {day: universe.on(day) for day in days}
    listed = source.instruments()
    for day, known in members.items():
        if not members_of(listed, known):
            raise ValueError(f"there are no prices for any member of {known.index} on {day}")
    market = ReplayProvider(source, days[0])
    # The account keeps the whole list: it needs the sector of a stock that has left the index.
    shown = ReplayProvider(source, days[0], universe)
    account: PaperAccount
    if account_factory is None:
        # The clock follows the replay, so past prices count as fresh and every run is the same.
        account = DatedPaperAccount(
            market,
            starting_cash,
            limits,
            costs=costs,
            slippage_bps=slippage_bps,
            account_id="backtest",
            clock=SessionClock(market),
            bands=bands,
            rules=rules,
        )
    else:
        account = account_factory(market)
    # A replay clock spaces the orders by itself, so there is nothing to wait for.
    pause: Callable[[float], None] = time.sleep if account_factory else lambda _: None
    run = TradingRun(account, shown, strategy, sizing=sizing, automatic=False, pause=pause)

    equity: list[float] = []
    decisions: dict[date, dict[str, float]] = {}
    sent: list[Sent] = []
    fills: list[Filled] = []
    cancelled: list[str] = []
    splits: list[Split] = []
    orders: dict[str, OrderView] = {}
    ledger: list[Entry] = []
    events: list[DomainEvent] = []
    stopped_on = None
    for done, day in enumerate(days, start=1):
        market.advance_to(day)
        shown.advance_to(day)
        now, targets = run.step()
        sent += now
        if targets is not None:
            decisions[day] = targets
        snapshot = account.snapshot()
        equity.append(float(snapshot.equity))
        for event in account.drain_events():
            events.append(event)
            if "order" in event.payload:
                state = event.payload["order"]
                orders[state["id"]] = Order.from_state(state).view(synthetic=snapshot.synthetic)
            if "entry" in event.payload:
                ledger.append(Entry.from_state(event.payload["entry"]))
            if event.type == "OrderCanceled":
                order = event.payload["order"]
                replaced = order["reason_code"] == ReasonCode.CANCELED_BY_USER
                cancelled.append("Replaced by a newer decision." if replaced else order["reason"])
            elif event.type == "OrderExpired":
                cancelled.append("It didn't fill in the session it was for.")
            elif event.type == "SharesSplit":
                symbol, ratio = event.payload["entry"]["symbol"], Fraction(event.payload["ratio"])
                splits.append(Split(day=day, symbol=symbol, ratio=ratio))
            elif event.type == "OrderFilled":
                fill = event.payload["entry"]["fill"]
                fills.append(
                    Filled(
                        day=day,
                        symbol=fill["symbol"],
                        side=fill["side"],
                        quantity=fill["quantity"],
                        price=float(fill["price"]),
                        charges=float(fill["charges"]),
                    )
                )
        if stopped_on is None and snapshot.trading_state == "HALTED":
            stopped_on = day
        if on_session is not None:
            on_session(done, len(days))

    index = pd.DatetimeIndex(days)
    meta = source.meta()
    final = account.snapshot()
    used = account.bands if isinstance(account, DatedPaperAccount) else PriceBands()
    return RunResult(
        equity=pd.Series(equity, index=index, dtype=float),
        benchmark=_benchmark(
            source,
            days,
            members,
            strategy,
            decisions,
            cash=float(account.starting_cash),
            slippage_bps=slippage_bps,
            costs=account.costs,
        ),
        decisions=decisions,
        sent=sent,
        fills=_with_slippage(source, fills),
        account=final,
        synthetic=meta.synthetic,
        source=meta.source,
        adjusted=meta.adjusted,
        cancelled=cancelled,
        bands=used,
        stopped_on=stopped_on,
        untraded=_untraded(source, final, days[-1]),
        splits=splits,
        orders=list(orders.values()),
        ledger=ledger,
        versions=versions_of(source, account, days, used, members, rules),
        spec=_spec(
            strategy,
            sizing,
            days,
            account,
            used,
            slippage_bps,
            universe,
            custom=account_factory is not None,
            rules=rules is not None,
        ),
        started_at=started_at,
        finished_at=datetime.now(UTC),
        members=members,
        unpriced=sorted(
            {str(m) for known in members.values() for m in known.members}
            - {f"{i.exchange}:{i.symbol}" for i in listed}
        ),
        blocked={reason.value: count for reason, count in account.blocked.items()},
        events=events,
        rules=rules,
        starts_late=days[0] > asked[0],
    )


def _untraded(source: MarketDataProvider, account: AccountSnapshot, day: date) -> list[str]:
    held = [p.symbol for p in account.positions]
    if not held:
        return []
    close = source.raw_closes(held, start=day, end=day)
    return [s for s in held if close.empty or not np.isfinite(close[s].iloc[-1])]


def _benchmark(
    source: MarketDataProvider,
    days: list[date],
    members: Mapping[date, IndexMembers],
    strategy: Strategy,
    decided: Iterable[date],
    *,
    cash: float,
    slippage_bps: float,
    costs: str,
) -> pd.Series[float]:
    """Daily returns of the stocks the strategy could choose from, in equal parts, after costs."""
    listed = source.instruments()
    own = getattr(strategy, "symbols", None)
    choices = {day: shown_on(listed, members, day) & set(own or _names(listed)) for day in days}
    close = source.panel(_names(listed), start=days[0], end=days[-1])["close"]
    return equal_parts(
        close, choices, list(decided), cash=cash, slippage_bps=slippage_bps, costs=costs
    )


def _names(listed: list[Instrument]) -> list[str]:
    return [i.symbol for i in listed]


def _with_slippage(source: MarketDataProvider, fills: list[Filled]) -> list[Filled]:
    """What each fill lost against the close it was made at."""
    if not fills:
        return []
    symbols = sorted({f.symbol for f in fills})
    closes = source.raw_closes(symbols, start=fills[0].day, end=fills[-1].day)
    out = []
    for f in fills:
        lost = (f.price - float(closes[f.symbol].loc[pd.Timestamp(f.day)])) * f.quantity
        out.append(replace(f, slippage=round(lost if f.side == "BUY" else -lost, 2)))
    return out


def _spec(
    strategy: Strategy,
    sizing: Sizing,
    days: list[date],
    account: PaperAccount,
    bands: PriceBands,
    slippage_bps: float,
    universe: IndexUniverse | None,
    custom: bool,
    rules: bool,
) -> dict[str, Any]:
    """The run's settings as plain JSON values, with the days it really used."""
    settings = asdict(sizing) if is_dataclass(sizing) and not isinstance(sizing, type) else None
    return {
        "account": "custom" if custom else "backtest",
        "strategy": {
            "type": type(strategy).__name__,
            "id": strategy.id,
            "settings": getattr(strategy, "settings", None),
        },
        "sizing": {
            "type": getattr(sizing, "__name__", type(sizing).__name__),
            "settings": settings,
        },
        "start": days[0].isoformat(),
        "end": days[-1].isoformat(),
        "starting_cash": str(account.starting_cash),
        "slippage_bps": float(slippage_bps),
        "costs": account.costs,
        "limits": account.limits.model_dump(mode="json"),
        "bands": bands.to_state(),
        "universe": None if universe is None else universe.index,
        "rules": rules,  # whether it had the exchange's own; versions.data holds what they said
    }
