"""A company's BSE listing works like its NSE one, and never widens a limit."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from harness.domain import InstrumentId, company_of
from harness.market import SyntheticProvider, UnknownSymbol, listings, market_overview
from harness.paper import OrderTicket, PaperAccount, RiskLimits
from harness.risk import InstrumentRule
from harness.testing import FrameProvider, SessionClock, frame

FLAT = {"A": [100.0] * 4, "BSE:A": [101.0] * 4}
WIDE = RiskLimits(max_sector_pct=100, max_position_pct=25)


def account(limits: RiskLimits = WIDE) -> PaperAccount:
    provider = FrameProvider(frame(FLAT), 1)
    return PaperAccount(provider, limits=limits, clock=SessionClock(provider))


def buy(symbol: str, quantity: int) -> OrderTicket:
    return OrderTicket(symbol=symbol, side="BUY", quantity=quantity)


def test_an_id_reads_and_writes_the_symbol_of_either_exchange() -> None:
    for symbol in ("INFY", "BSE:INFY"):
        assert InstrumentId.of(symbol).key == symbol
        assert company_of(symbol) == "INFY"
    assert InstrumentId.of("BSE:INFY") == "BSE:INFY"


def test_sample_prices_have_both_exchanges(demo: SyntheticProvider) -> None:
    nse = demo.instruments()
    every = listings(demo)
    assert [i.symbol for i in every[len(nse) :]] == [f"BSE:{i.symbol}" for i in nse]
    here, there = demo.bars("ZELQORA")[0], demo.bars("BSE:ZELQORA")[0]
    assert [bar.date for bar in here] == [bar.date for bar in there]
    assert here != there
    assert all(abs(a.close / b.close - 1) < 0.01 for a, b in zip(here, there, strict=True))
    assert all(b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high for b in there)
    with pytest.raises(UnknownSymbol):
        demo.bars("BSE:NOPE")


def test_the_market_counts_each_company_once(demo: SyntheticProvider) -> None:
    breadth = market_overview(demo).breadth
    counted = breadth.advances + breadth.declines + breadth.unchanged
    assert counted == len(demo.instruments())


def test_a_bse_order_fills_at_the_bse_price_and_is_a_position_of_its_own() -> None:
    acc = account()
    acc.place_order(buy("BSE:A", 10))
    acc.place_order(buy("A", 5))
    acc.provider.advance()
    held = {p.symbol: p for p in acc.snapshot().positions}
    assert {symbol: p.quantity for symbol, p in held.items()} == {"A": 5, "BSE:A": 10}
    assert held["BSE:A"].last_price > held["A"].last_price
    assert acc.reconcile() == []
    saved = json.loads(json.dumps(acc.to_state()))
    assert PaperAccount.from_state(saved, acc.provider, clock=acc._clock).to_state() == saved


def test_both_listings_share_the_limit_for_one_stock() -> None:
    acc = account()
    assert acc.place_order(buy("A", 1500)).status == "OPEN"  # 15% of the account
    refused = acc.place_order(buy("BSE:A", 1500))
    assert (refused.status, refused.reason_code) == ("REJECTED", "MAX_POSITION")
    assert acc.place_order(buy("BSE:A", 500)).status == "OPEN"
    used = next(use for use in acc.risk().limits if use.name == "max_position_pct")
    assert used.subject == "A"
    assert used.used is not None and Decimal(20) < Decimal(used.used) < Decimal(21)


def test_a_stock_that_is_switched_off_is_off_on_both_exchanges() -> None:
    off = InstrumentRule(tradable=False)
    limits = RiskLimits(instrument_rules={"A": off, "BSE:A": InstrumentRule(lot_size=5)})
    refused = account(limits).place_order(buy("BSE:A", 5))
    assert (refused.status, refused.reason_code) == ("REJECTED", "NOT_TRADABLE")
    assert limits.rule("BSE:A").lot_size == 5
    assert RiskLimits(instrument_rules={"BSE:A": off}).rule("A").tradable
