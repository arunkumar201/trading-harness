"""The Indian market rules, one by one and inside the paper adapter."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import count
from typing import Any

import pytest
from harness.calendar import IST
from harness.domain import InstrumentId, Price, Quality, Quantity, Quote
from harness.execution import (
    BlockReason,
    ExecutionEvent,
    IndianMarketRules,
    OrderFilled,
    PaperExecution,
    RuleSettings,
    StockDay,
)
from harness.execution.rules import (
    band_block,
    band_limits,
    impact,
    listing_block,
    settled_left,
    volume_left,
)
from harness.orders import Order, OrderTicket
from harness.sample import read_trades
from hypothesis import given
from hypothesis import strategies as st

D = Decimal
TEN = datetime(2026, 12, 21, 10, tzinfo=IST)  # a Monday
STOCK = StockDay(tick=D("0.05"), band=D("0.10"), previous_close=D("100"))
ONLY_BANDS = RuleSettings.off().model_copy(update={"bands": True})
ONLY_VOLUME = RuleSettings.off().model_copy(update={"volume_share": D("0.05")})
ONLY_T1 = RuleSettings.off().model_copy(update={"settlement": True})
LIMIT = {"order_type": "LIMIT", "price": 100}


class Venue:
    """An adapter with rules, fed one bar a minute as if each were a single trade."""

    def __init__(
        self,
        settings: RuleSettings | None = None,
        stock: StockDay | None = STOCK,
        settled: int = 10_000,
        **adapter: Any,
    ) -> None:
        self.now, self.settled, self.numbers = TEN, settled, count(1)
        self.asked: list[tuple[str, date]] = []

        def facts(instrument_id: InstrumentId, day: date) -> StockDay | None:
            self.asked.append((instrument_id, day))
            return stock

        rules = IndianMarketRules(facts, lambda _: self.settled, settings)
        self.adapter = PaperExecution(lambda: self.now, rules=rules, **adapter)

    def submit(self, side: str = "BUY", quantity: int = 100, id: str = "o1", **kw: Any) -> None:
        self.adapter.submit(make(id, side, quantity, self.now, **kw))

    def bar(self, price: str, volume: int | None, seconds: int = 60) -> list[tuple[int, Decimal]]:
        """Shares and price of each fill."""
        self.now += timedelta(seconds=seconds)
        quote = Quote(
            instrument_id=InstrumentId("NSE:A"),
            last=Price(price),
            exchange_ts=self.now,
            received_ts=self.now,
            sequence=next(self.numbers),
            provider="test",
            quality=Quality.OK,
        )
        events = self.adapter.on_quote(quote, None if volume is None else Quantity(volume))
        return [(e.quantity, e.price) for e in events if isinstance(e, OrderFilled)]

    def reasons(self) -> list[str]:
        return [b.reason.value for b in self.adapter.take_blocked()]


def make(order_id: str, side: str, quantity: int, at: datetime, **kwargs: Any) -> Order:
    return Order.create(
        OrderTicket(symbol="A", side=side, quantity=quantity, **kwargs),
        order_id=order_id,
        account_id="a",
        event_id=f"{order_id}-0",
        sequence=1,
        at=at,
        limits_version=1,
        last_price=D("100"),
    )


# --- each rule by itself --------------------------------------------------------------------------


def test_band_limits_round_to_the_tick_inside_the_band() -> None:
    assert band_limits(D("101.35"), D("0.05"), D("0.05")) == (D("96.30"), D("106.40"))
    assert band_limits(D("101.35"), D("0.05"), D("0.01")) == (D("96.29"), D("106.41"))


@pytest.mark.parametrize(
    ("side", "price", "reason"),
    [
        ("BUY", "110", "UPPER_BAND"),
        ("BUY", "109.95", None),
        ("BUY", "90", None),
        ("SELL", "90", "LOWER_BAND"),
        ("SELL", "90.05", None),
        ("SELL", "110", None),
    ],
)
def test_band_block(side: Any, price: str, reason: str | None) -> None:
    assert band_block(side, D(price), D("90"), D("110")) == reason


def test_listing_block() -> None:
    assert listing_block(None) is BlockReason.NOT_LISTED
    assert listing_block(StockDay(D("0.05"), None, halted=True)) is BlockReason.HALTED
    assert listing_block(STOCK) is None


@pytest.mark.parametrize(
    ("volume", "taken", "left"), [(1000, 0, 50), (1000, 30, 20), (1000, 60, 0), (19, 0, 0)]
)
def test_volume_left(volume: int, taken: int, left: int) -> None:
    assert volume_left(volume, D("0.05"), taken) == left


def test_settled_left() -> None:
    assert [settled_left(100, sold) for sold in (0, 40, 120)] == [100, 60, 0]


def test_impact_grows_with_the_share_of_the_volume() -> None:
    assert [impact(D(100), shares, 1000) for shares in (0, 50, 1000)] == [0, 5, 100]
    assert impact(D(100), 0, 0) == 0


def test_a_band_needs_the_price_it_is_measured_from() -> None:
    with pytest.raises(ValueError, match="price band"):
        StockDay(tick=D("0.05"), band=D("0.10"))


# --- in the adapter -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "locked", "free", "reason"),
    [("BUY", "110", "109", "UPPER_BAND"), ("SELL", "90", "91", "LOWER_BAND")],
)
def test_no_fill_on_a_day_locked_at_the_band(
    side: str, locked: str, free: str, reason: str
) -> None:
    venue = Venue()
    venue.submit(side)
    assert [venue.bar(locked, 100_000) for _ in range(5)] == [[]] * 5
    assert venue.reasons() == [reason]  # once, not for every bar
    assert venue.reasons() == []
    assert [shares for shares, _ in venue.bar(free, 100_000)] == [100]
    assert venue.asked[0] == ("NSE:A", TEN.date())


def test_the_other_side_fills_at_the_band() -> None:
    venue = Venue(ONLY_BANDS)
    venue.submit("SELL", **LIMIT)
    assert venue.bar("110", 1000) == [(100, D("110"))]


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_a_price_outside_the_band_fills_nobody(side: str) -> None:
    venue = Venue()
    venue.submit(side)
    assert venue.bar("120", 100_000) == venue.bar("80", 100_000) == []
    assert venue.reasons() == ["OUTSIDE_BAND"]


def test_slippage_stops_at_the_band() -> None:
    venue = Venue(ONLY_BANDS, slippage_bps=100)
    venue.submit()
    assert venue.bar("109.95", 1000) == [(100, D("110"))]


def test_a_stock_without_a_fixed_band_fills_at_any_price() -> None:
    venue = Venue(stock=StockDay(tick=D("0.05"), band=None))
    venue.submit(**(LIMIT | {"price": 150}))
    assert venue.bar("150", 100_000) == [(100, D("150"))]


def test_a_limit_order_that_the_price_did_not_reach_is_not_blocked() -> None:
    venue = Venue()
    venue.submit(**LIMIT)
    assert venue.bar("110", 100_000) == []
    assert venue.reasons() == []


def test_an_order_for_a_fifth_of_the_volume_gets_a_twentieth_in_each_bar() -> None:
    venue = Venue(ONLY_VOLUME, slippage_bps=0)
    venue.submit(quantity=200)
    fills = [venue.bar("100", 1000) for _ in range(5)]
    assert fills == [[(50, D("100"))]] * 4 + [[]]
    assert venue.reasons() == ["VOLUME_LIMIT"]


def test_a_bar_of_many_trades_counts_only_what_has_traded_so_far() -> None:
    venue = Venue(ONLY_VOLUME)
    venue.submit()
    filled = [sum(s for s, _ in venue.bar("100", 30, seconds=10)) for _ in range(7)]
    # The first five trades are in one minute with 30, 60, 90, 120 and 150 shares so far.
    assert filled == [1, 2, 1, 2, 1, 1, 2]


def test_what_is_left_at_the_close_expires() -> None:
    venue = Venue(ONLY_VOLUME)
    venue.submit()
    venue.bar("100", 1000)
    venue.now = TEN.replace(hour=15, minute=30)
    assert [e.type for e in venue.adapter.expire()] == ["OrderExpired"]


def test_a_trade_without_its_quantity_fills_nothing() -> None:
    venue = Venue()
    venue.submit()
    assert venue.bar("100", None) == []
    assert venue.reasons() == ["VOLUME_UNKNOWN"]


def test_shares_bought_today_cannot_be_sold_today() -> None:
    venue = Venue(ONLY_T1, settled=0)
    venue.submit("SELL")
    assert venue.bar("100", 100_000) == []
    assert venue.reasons() == ["NOT_SETTLED"]
    venue.settled = 60
    assert [s for s, _ in venue.bar("100", 100_000)] == [60]


def test_two_sells_cannot_both_have_the_same_shares() -> None:
    venue = Venue(ONLY_T1, settled=100)
    venue.submit("SELL", 80, "first")
    venue.submit("SELL", 80, "second")
    assert [s for s, _ in venue.bar("100", 100_000)] == [80, 20]
    venue.settled = 30  # the books now have both sales, and more shares are free
    assert [s for s, _ in venue.bar("100", 100_000, seconds=1)] == [30]


@pytest.mark.parametrize(
    ("stock", "reason"),
    [
        (None, "NOT_LISTED"),
        (StockDay(D("0.05"), D("0.10"), D("100"), halted=True), "HALTED"),
    ],
)
def test_a_halted_or_unlisted_day_fills_nothing(stock: StockDay | None, reason: str) -> None:
    venue = Venue(stock=stock)
    venue.submit()
    assert venue.bar("100", 0) == venue.bar("100", 100_000) == []
    assert venue.reasons() == [reason]


def test_a_stock_listed_today_is_measured_from_its_issue_price() -> None:
    listed = StockDay(tick=D("0.05"), band=D("0.05"), previous_close=D("80"))
    venue = Venue(stock=listed)
    venue.submit()
    assert venue.bar("84", 100_000) == []
    assert venue.reasons() == ["UPPER_BAND"]
    assert len(venue.bar("83", 100_000)) == 1


def test_a_market_order_pays_more_for_a_larger_share_at_the_stocks_own_tick() -> None:
    settings = RuleSettings(impact_bps=D(1000))
    prices = []
    for volume in (100_000, 2000):  # the order is 0.1% of one bar and 5% of the other
        venue = Venue(settings, stock=StockDay(tick=D("0.01"), band=None))
        venue.submit()
        prices += venue.bar("100", volume)
    # 5 basis points, and 1 or 50 more
    assert prices == [(100, D("100.06")), (100, D("100.55"))]


def test_a_result_can_store_the_settings() -> None:
    settings = RuleSettings(volume_share=D("0.1"))
    assert RuleSettings.model_validate_json(settings.model_dump_json()) == settings
    assert RuleSettings().volume_share == D("0.05")
    with pytest.raises(ValueError, match="volume_share"):
        RuleSettings(volume_share=D("1.5"))


TICKS = st.integers(1700, 2300).map(lambda n: D(n) * D("0.05"))


@given(
    st.lists(
        st.tuples(st.sampled_from(["BUY", "SELL"]), st.integers(1, 400), st.none() | TICKS),
        min_size=1,
        max_size=4,
    ),
    st.lists(st.tuples(TICKS, st.integers(0, 3000), st.integers(1, 90)), max_size=25),
)
def test_no_fill_is_outside_the_band_or_above_the_volume_share(
    orders: list[tuple[str, int, Decimal | None]], trades: list[tuple[Decimal, int, int]]
) -> None:
    venue = Venue(slippage_bps=50)
    for n, (side, quantity, limit) in enumerate(orders):
        kwargs = {} if limit is None else {"order_type": "LIMIT", "price": float(limit)}
        venue.submit(side, quantity, f"o{n}", **kwargs)
    volumes: Counter[datetime] = Counter()
    taken: Counter[tuple[str, datetime]] = Counter()
    for price, volume, seconds in trades:
        venue.now += timedelta(seconds=seconds)
        minute = venue.now.replace(second=0)
        volumes[minute] += volume
        quote = Quote(
            instrument_id=InstrumentId("NSE:A"),
            last=Price(price),
            exchange_ts=venue.now,
            received_ts=venue.now,
            sequence=next(venue.numbers),
            provider="test",
            quality=Quality.OK,
        )
        for event in venue.adapter.on_quote(quote, Quantity(volume)):
            if isinstance(event, OrderFilled):
                assert 90 <= event.price <= 110
                taken[event.order_id, minute] += event.quantity
                assert taken[event.order_id, minute] <= volumes[minute] * D("0.05")


def replay(rules: IndianMarketRules | None) -> tuple[bytes, Counter[BlockReason]]:
    """The recorded day, with orders of each side and type for each stock."""
    now = datetime(2026, 12, 21, 8, 30, tzinfo=IST)
    adapter = PaperExecution(lambda: now, rules=rules)
    events: list[ExecutionEvent] = []
    numbers = count(1)
    for n, trade in enumerate(read_trades()):
        quote = trade.quote
        now = max(now, quote.received_ts)
        events += adapter.on_quote(quote, trade.quantity)
        if n % 500 == 0:
            for side in ("BUY", "SELL"):
                for kwargs in ({}, {"order_type": "LIMIT", "price": round(float(quote.last), 1)}):
                    order = make(f"o{next(numbers)}", side, 2000, now, **kwargs)
                    order.symbol = quote.instrument_id.symbol
                    adapter.submit(order)
    now = datetime(2026, 12, 21, 15, 30, tzinfo=IST)
    events += adapter.expire()
    blocked = Counter(b.reason for b in adapter.take_blocked())
    return "\n".join(e.model_dump_json() for e in events).encode(), blocked


def test_with_all_rules_off_the_recorded_day_equals_the_plain_adapter() -> None:
    # Facts that would stop or change every fill if a rule still looked at them.
    odd = StockDay(tick=D("5"), band=D("0.01"), previous_close=D("1"), halted=True)
    plain, _ = replay(None)
    off, blocked = replay(IndianMarketRules(lambda *_: odd, lambda _: 0, RuleSettings.off()))
    assert b"OrderFilled" in plain
    assert off == plain
    assert not blocked


def test_the_recorded_day_with_rules_is_the_same_twice() -> None:
    def rules() -> IndianMarketRules:
        return IndianMarketRules(lambda *_: StockDay(D("0.05"), None), lambda _: 10**6)

    first = replay(rules())
    assert first == replay(rules())
    assert first[0] != replay(None)[0]
    assert set(first[1]) == {BlockReason.VOLUME_LIMIT}
